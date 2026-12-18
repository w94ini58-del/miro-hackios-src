#!/usr/bin/env python3
"""miro（REDMI K80 Pro / SM8650 / Adreno 750）适配补丁，在 xnu26/apply.sh 之后、编译之前跑。

K90(annibale) 是 SM8750 + Adreno 830，hackios 里的 adreno8 寄存器阶梯和
AnnibaleGPU 服务都是照着 830 写的。miro 是 8 Gen 3 + Adreno 750，阶梯第 5 步
在 GPUCC 寄存器回读上原地不动（内核日志最后一行的位置）。这两处都不是启动必需，
先关掉，换取内核能继续走到磁盘/launchd。
"""
import io
import os
import sys


def patch(path, anchor, insert, marker):
    with io.open(path, encoding='utf-8') as f:
        text = f.read()
    if marker in text:
        print('already patched: %s' % path)
        return
    if text.count(anchor) != 1:
        sys.exit('anchor not unique in %s (%d hits)' % (path, text.count(anchor)))
    with io.open(path, 'w', encoding='utf-8') as f:
        f.write(text.replace(anchor, anchor + insert))
    print('patched: %s' % path)


root = sys.argv[1] if len(sys.argv) > 1 else '.'
patch(os.path.join(root, 'xnu/files/bsd/dev/adreno8/adreno8.c'),
      'adreno8_init(void)\n{\n',
      '\t/* miro: this stepper drives the Adreno 830; skip it on the 750 */\n'
      '\tadreno8_init_done = true;\n\treturn;\n',
      'skip it on the 750')
patch(os.path.join(root, 'xnu/files/iokit/Kernel/AnnibaleGPU.cpp'),
      'AnnibaleGPUStart(void)\n{\n',
      '\treturn false;\t/* miro: no Adreno 830 service on this phone */\n',
      'no Adreno 830 service')

# ---- 观测补丁（mode=log 或 all 都打）：把 SMP 启动的每一步打到控制台 --------------------
patch(os.path.join(root, 'xnu/files/osfmk/arm64/psci_smp.c'),
      '\tos_atomic_store(&psci_smp_cpu_stage[cpu], PSCI_SMP_CPU_ASKED, release);',
      '\tprintf("miro: CPU_ON cpu %d mpidr %#x entry %#llx hvc %u\\n", cpu, (unsigned)phys_id,\n'
      '\t    (unsigned long long)entry, (unsigned)psci_smp_hvc);\n',
      'miro: CPU_ON cpu ')
patch(os.path.join(root, 'xnu/files/osfmk/arm64/psci_smp.c'),
      '\tstatus = psci_call(PSCI_CPU_ON, phys_id, entry, 0);\n',
      '\tprintf("miro: CPU_ON returned %lld\\n", (long long)status);\n',
      'miro: CPU_ON returned')
patch(os.path.join(root, 'xnu/files/iokit/Kernel/GenericARMPE.cpp'),
      '\t\tcpus[master_cpu]->run();\n',
      '\t\tIOLog("miro: running master cpu %u, %u cores registered\\n", master_cpu, count);\n',
      'miro: running master cpu')
patch(os.path.join(root, 'xnu/files/iokit/Kernel/GenericARMPE.cpp'),
      '\t\t\t\tif (later != 0 && ml_get_topology_info()->cpus[number].l2_access_penalty != 0) {\n'
      '\t\t\t\t\tcontinue;\n'
      '\t\t\t\t}\n',
      '\t\t\t\tIOLog("miro: running cpu %u\\n", number);\n',
      'miro: running cpu ')
patch(os.path.join(root, 'xnu/files/iokit/Kernel/GenericARMPE.cpp'),
      '\t\t\t\tcpus[number]->run();\n',
      '\t\t\t\tIOLog("miro: running cpu %u\\n", number);\n',
      'miro: running cpu ')

# ---- miro：IONVRAM（Apple 的 NVRAM 服务）在这里起不来 --------------------------------
# 真机日志停在 IONVRAM.cpp:start:1447 的 DEBUG_ALWAYS("...") 之后，即 IODTNVRAM::start()
# 一进门就卡住（super::start 里等一个永远不来的东西）。K80 Pro 没有 Apple 的 nvram 分区，
# 这个服务对本机没有意义，用 boot-arg ionvram=0 直接短路，让启动继续往后走。
# 注意：IONVRAM.cpp 是 Apple 原树里的文件（apply.sh 铺到 xnu-src/xnu-12377.121.6/），
# 不在 xnu/files/ 覆盖层里，所以这里直接改源码树。
import glob as _glob
_c = _glob.glob(os.path.join(root, 'xnu-src', '*', 'iokit', 'Kernel', 'IONVRAM.cpp'))
if _c:
    patch(_c[0],
          'IODTNVRAM::start(IOService *provider)\n{\n\tOSSharedPtr<OSNumber> version;\n\n'
          '\tDEBUG_ALWAYS("...\\n");\n\n',
          '\tint miro_skip_nvram = 0;\n'
          '\tif (PE_parse_boot_argn("ionvram", &miro_skip_nvram, sizeof(miro_skip_nvram)) && miro_skip_nvram == 0) {\n'
          '\t\tIOLog("miro: IODTNVRAM::start bypassed (ionvram=0)\\n");\n'
          '\t\treturn false;\n'
          '\t}\n\n',
          'IODTNVRAM::start bypassed')
    print('miro-patch: IONVRAM bypass ->', _c[0])
else:
    print('miro-patch: IONVRAM.cpp not found (xnu-src/*/iokit/Kernel)')
# ---- miro：卡死看门狗 ------------------------------------------------------------------
# try32/33/34 的教训：rc 里 exec 出去的程序（真 launchd）不退出，init 就卡在 wait4 上，
# 内核再也拿不到"跑完"的机会，loader 的 USB 服务跟着停摆——日志一条都拿不回来，只能靠
# 手机屏幕照片猜。这个看门狗在内核里自己数秒：从第一次进 cpu_idle / 第一次时钟中断开始，
# 过了 mirowdt 秒（默认 80，mirowdt=0 关掉）还没走到结束，就主动 panic。
# panic 会走 loader_fault_log()（这个 port 本来就有），把现场交给 loader；loader 那边的
# 异常/fault 服务会重新枚举 USB 并保留 300 s，我们就能把整段内核日志拉回来。
import glob as _glob2

_wdt_code = (
    '\n/* miro: watchdog — hand the machine back to the loader instead of hanging in silence */\n'
    '#include <pexpert/pexpert.h>\n'
    '#include <kern/debug.h>\n'
    '#include <kern/misc_protos.h>\n'
    '\n'
    'static uint64_t miro_wdt_start, miro_wdt_secs;\n'
    '\n'
    'void\n'
    'miro_wdt_tick(void)\n'
    '{\n'
    '\tuint64_t now = __builtin_arm_rsr64("CNTVCT_EL0");\n'
    '\tuint64_t freq = (uint64_t)gPEClockFrequencyInfo.timebase_frequency_hz;\n'
    '\n'
    '\tif (miro_wdt_start == 0) {\n'
    '\t\tint secs = 80;\n'
    '\t\tif (!PE_parse_boot_argn("mirowdt", &secs, sizeof(secs))) {\n'
    '\t\t\tsecs = 80;\n'
    '\t\t}\n'
    '\t\tmiro_wdt_secs = (secs > 0) ? (uint64_t)secs : 0;\n'
    '\t\tmiro_wdt_start = now | 1;\n'
    '\t\treturn;\n'
    '\t}\n'
    '\tif (miro_wdt_secs != 0 && freq != 0 && (now - miro_wdt_start) / freq >= miro_wdt_secs) {\n'
    '\t\tuint64_t secs = miro_wdt_secs;\n'
    '\t\tmiro_wdt_secs = 0;\n'
    '\t\tpanic("miro: no progress for %llu s (watchdog)", (unsigned long long)secs);\n'
    '\t}\n'
    '}\n')

_cpu = _glob2.glob(os.path.join(root, 'xnu-src', '*', 'osfmk', 'arm64', 'cpu.c'))
if _cpu:
    patch(_cpu[0],
          '#include <kern/machine.h>\n',
          _wdt_code,
          'miro_wdt_tick')
    patch(_cpu[0],
          'void __attribute__((noreturn))\ncpu_idle(void)\n{\n',
          '\tmiro_wdt_tick();\n',
          '\tmiro_wdt_tick();\n')
    print('miro-patch: watchdog ->', _cpu[0])
else:
    print('miro-patch: cpu.c not found (xnu-src/*/osfmk/arm64)')

_sleh = _glob2.glob(os.path.join(root, 'xnu-src', '*', 'osfmk', 'arm64', 'sleh.c'))
if _sleh:
    patch(_sleh[0],
          'void sleh_irq(arm_saved_state_t *);\n',
          '\nextern void miro_wdt_tick(void);\n',
          'extern void miro_wdt_tick')
    patch(_sleh[0],
          '\tentropy_collect();\n',
          '\tmiro_wdt_tick();\n',
          '\tmiro_wdt_tick();\n')
    print('miro-patch: watchdog tick in iglobal ->', _sleh[0])
else:
    print('miro-patch: sleh.c not found (xnu-src/*/osfmk/arm64)')
