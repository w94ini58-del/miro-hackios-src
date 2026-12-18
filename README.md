# miro-hackios-src — REDMI K80 Pro (miro / SM8750) 上跑 HackiOS(XNU) 的可用源码与产物

2026-12-18 断点快照。当前状态：XNU 能起、APFS 卷能只读挂上（1530 文件 / 112 目录），
`vfs_switch_root` 通过，卡在 `init: data volume mount failed`（userdata 尾部卷被 f2fs discard 抹掉，
需整卷写回）；之后才是 `launchd.ios` 的 dyld 共享缓存 platform 判读实验。

- `loader/`  xnuloader 源码（clang-14 + `EXTRA_CFLAGS="-DDIRECT_PHONE_PLAT -O0"` 编出 `loader-phone.efi`）
- `build/`   可用产物：`Mu-miro-ios-try62.img`、`loader-phone.efi`、`miro-patch.py`（CI 内核适配）、`mkimg.py`（打包）、`writevol.ps1`/`verifypiece.ps1`（整卷写回 / 单片校验）
- `volume-pieces/` 4 MiB 分片工具：`p0005c.bin`(缓存 platform=11)、`p0005d.bin`(=1)、`manifest.txt`（基线卷 1298 片哈希）
- `docs/RESUME.md` 断点续跑手册：卷布局、今天的根因、铁律、写回流程、下一个实验

基线卷（5,442,633,728 B）不入库，sha256 `108ef15a365a9667047f493b01afc039dc8b8baa8567327c8d0e70a5f2535126`，
用 `mkapfs.py -z --plain System/Library/Caches/com.apple.dyld --blocks 1296000` 打 annibale + xdata 拼出。
