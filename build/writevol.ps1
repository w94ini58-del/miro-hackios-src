param(
  [string]$Parts="C:\Users\Admin\miro\try60\volparts",
  [string]$Patched5="C:\Users\Admin\miro\try60\p63\p0005c.bin",
  [int]$From=0,[int]$To=1297,
  [int]$DelayMs=60
)
$fb="C:\Users\Admin\platform-tools\fastboot.exe"
$tmp=Join-Path $env:TEMP "mirovol"
New-Item -ItemType Directory -Force -Path $tmp | Out-Null
$piece=Join-Path $tmp "piece.bin"
# 512 MiB 分片 = 128 个 4 MiB 分片，按顺序切，不需要拼整卷
$partSize=512MB; $pieceSize=4MB
& $fb oem "diskprobe 144680" | Out-Null
& $fb oem diskwrite | Out-Null
& $fb oem diskrewind | Out-Null
for($i=$From;$i -le $To;$i++){
  if($i -eq 5 -and (Test-Path $Patched5)){ Copy-Item $Patched5 $piece -Force }
  else {
    $p=[math]::Floor($i*$pieceSize/$partSize)
    $off=$i*$pieceSize - $p*$partSize
    $src=Join-Path $Parts ("vp{0:d2}" -f $p)
    if(-not (Test-Path $src)){ "missing part $p for piece $i"; break }
    $fs=[IO.File]::OpenRead($src); $fs.Position=$off
    $buf=New-Object byte[] $pieceSize; $n=$fs.Read($buf,0,$pieceSize); $fs.Close()
    [IO.File]::WriteAllBytes($piece,$buf[0..($n-1)])
  }
  & $fb stage $piece | Out-Null
  if($i % 50 -eq 0){ "piece $i staged" }
  Start-Sleep -Milliseconds $DelayMs
}
& $fb oem "diskwrite end" | Out-Null
"done, now: fastboot oem run"
