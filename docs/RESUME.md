# HackiOS on REDMI K80 Pro (miro, SM8750) — 断点续跑手册（2026-12-18 夜）

目标：`fastboot boot` 进 xnuloader → XNU 挂 APFS 只读卷 → init → switch_root → launchd.ios → SpringBoard。
约束：无 Mac、无 root、不改 GPT/分区、不缩 f2fs、不走 DSU、只用 fastboot、可随时还原。

## 1. 卷布局（不要动）
- 容器 = 1,328,768 个 4096 B 块（5,442,633,728 B）= annibale 1,296,000 块 + xdata 32,768 块。
- 位置：userdata 尾部，`oem diskprobe 144680`（**十六进制**），绝对 LBA 0x795cd7b，分区内偏移 0x7661d7b，上方留 guard 0x8000 块。
- 分片 = 4 MiB = 1024 块；分片 p 的基址 = p*1024 块 → `oem diskseek <p*400 hex 小写>`（p0=0, p4=1000, p5=1400, p6=1800, p16=4000）。
- 基线卷：`root62c61d.apfs`，sha256 `108ef15a365a9667047f493b01afc039dc8b8baa8567327c8d0e70a5f2535126`，1298 片（末片 2,621,440 B）。片哈希清单见 `volume-pieces/manifest.txt`。

## 2. 今天查清的根因（关键）
**Android 一启动，f2fs 就会把 userdata 尾部的空闲区 discard 成 0，把我们的卷整片抹掉。**
症状链：`apfs mount ... failed: 22/5` → 内核日志 `apfs: block 4407: bad checksum` / `cannot read the container: 5`。
地雷：1298 片里 1253 片本应非零；线上实测只剩零星几片有内容（4、7、8… 全 0）。第 0 片（NXSB）与第 4 片（块 4407 所在）重写后就恢复了挂载：

```
apfs: volume 0 "annibale" of container 0 (at 0 MB): 1530 files, 112 directories, 1290248 blocks
apfs: /dev/ufs_darwin mounted on /annibale, read only, in 4 ms
vfs_switch_root : done shuffling mount points with error: 0
```

当前最后卡点：`init: data volume mount failed; stopping before launchd` —— xdata（/private/var，末 128 MiB，即第 1266~1297 片）也被抹了。
→ **必须整卷写回一遍**（约 5.0 GB），不再是补几片能解决的。

## 3. 铁律（今天踩出来的）
1. `fastboot stage` **只能发一次**。多发的会被当成下一次 download，在下一个块上再写 4 MiB，静默覆盖后一片（今天第 6 片被第 5 片内容整片覆盖）。
2. `oem dumpbackup N` 之后**等 250 ms** 再 `fastboot get_staged`，否则读到全 0 的假数据（会误判"分片被清零 304 字节"）。
3. 判断写入是否生效，看内核日志（挂载/文件数），不要只看 dumpbackup。
4. **不要让手机先启动 Android 再进 loader**；从 bootloader 直接 `fastboot boot` 上 xnuloader，避免再被 discard。
5. `oem diskseek` 参数必须小写十六进制，不带 0x；`diskseek 0` 后直接写第 0 片会失效，先 `oem diskrewind`。

## 4. 整卷写回流程（下次开工直接照做）
前提：基线卷的 11 个 512 MB 分片在本机 `try60\volparts\vp00..vp10`（512 MiB = 正好 128 个 4 MiB 分片，不用拼接，直接从分片里切）。
```powershell
sweep/writevol.ps1 -Parts C:\Users\Admin\miro\try60\volparts -Out vol62c61d.img   # 可选拼接校验
# 写盘（顺序写，不用逐片 seek）
fastboot oem diskprobe 144680
fastboot oem diskwrite
fastboot oem diskrewind
# 对 p=0..1297：从分片里切 4 MiB → fastboot stage <tmp>  （每片只发一次）
# 第 5 片改用带 platform=11(visionOS) 补丁的 p0005c.bin
fastboot oem diskwrite end
fastboot oem run            # 5 s 一次 oem log + get_staged，两次长度相同即停
```
起机判据：`1530 files, 112 directories` + `mounted on /annibale, read only` + `mount /private/var` 成功 + `exec /sbin/launchd.ios` 走到 dyld。

## 5. 下一个要验的实验（已定位、只差上机）
panic 文案 `Library not loaded: /usr/lib/swift/libswiftCore.dylib ... (wrong platform to load into process)` 已用 dyld 源码确认出自**共享缓存**路径（`JustInTimeLoader.cpp:makeJustInTimeLoaderDyldCache`），与磁盘文件无关；缓存镜像与 launchd 双方 `LC_BUILD_VERSION` 都是 platform=2(iOS)、minos 26.0，按源码本不该报错。
- 变体 C：缓存镜像 platform 2→11(visionOS) → `p0005c.bin`（卷偏移 0x14cf3d0 = 块 5327 = 第 5 片偏移 848,848）。
- 变体 D：2→1(macOS) → `p0005d.bin`。
判读：C 被接受 ⇒ dyld 确实在读我们这份缓存且进程平台是 iOS；D 被接受 ⇒ 进程平台其实是 macOS。

## 6. 目录内容
- `build/`：可用的内核 `dl36.bcm2837`（21,478,968 B, sha256 cb2bff2f…）、`loader-phone.efi`（191,488 B, 7d2e6bef…）、启动镜像 `Mu-miro-ios-try62.img`（36,872,192 B, 0aa7a8fc…）、`miro-patch.py`（CI 内核对 miro 的适配补丁）、`mkimg.py`（打包脚本）。
- `loader-src/`：xnuloader 全量源码（`loader_03_ufs_block_watch.inc` 里 `block_disk_*`、`loader_06_usb_entry.inc` 里 `disk_download`/`oem` 分发）。
- `volume-pieces/`：`manifest.txt`（1298 片哈希）+ `p0005.bin`（基线）/`p0005c.bin`（platform=11）/`p0005d.bin`（platform=1）。
- `scripts/`：`writevol.ps1`（整卷写回）、`verifypiece.ps1`（单片回读比对）。

## 7. 已验证做不通（勿重试）
Linux 本地编完整 XNU；apt/无 root；LLVM18；loader -O1/-O2/-Os；`oem screenshot`；`rec_secs`；`ufs=0`；`apfs_root_v=1`；ramfs 假设；`cpus=1`；annsh 冒充 launchd；单容器第二卷(var)；`oem diskprobe 0x…`；`ufsdarwin_read` 在 core0 调 UEFI Block I/O；内存版 darwin_var；给磁盘 dylib 打补丁；改 drec 名字/hash/inode 名字隐藏 swift（三刀无效，方向已被源码否定）；在 loader 里再 `fastboot boot` 同一镜像。
