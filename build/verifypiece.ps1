param([string]$Parts="C:\Users\Admin\miro\try60\volparts",[int]$Index=0)
$fb="C:\Users\Admin\platform-tools\fastboot.exe"; $tmp=Join-Path $env:TEMP "mirovol"; New-Item -ItemType Directory -Force -Path $tmp | Out-Null
$d=Join-Path $tmp "chk.bin"; Remove-Item $d -ErrorAction SilentlyContinue
& $fb oem "diskprobe 144680" | Out-Null
& $fb oem "dumpbackup $Index" | Out-Null
Start-Sleep -Milliseconds 250   # 必须等，否则读到全 0
& $fb get_staged $d | Out-Null
if(Test-Path $d){ "got " + (Get-FileHash $d -Algorithm SHA256).Hash } else { "dump failed" }
