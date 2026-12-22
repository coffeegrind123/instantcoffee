# GPU memory as Windows sees it, one line every 10 s: UTC time, adapter dedicated / shared, WSL VM dedicated / shared (MiB).
# nvidia-smi inside WSL2 cannot show memory that Windows has paged to system RAM; "shared" is that memory.
param([string]$Out, [double]$Hours = 8)
$c = '\GPU Adapter Memory(*)\Dedicated Usage', '\GPU Adapter Memory(*)\Shared Usage', '\GPU Process Memory(*)\Dedicated Usage', '\GPU Process Memory(*)\Shared Usage'
$end = (Get-Date).AddHours($Hours)
while ((Get-Date) -lt $end) {
  $vm = @(Get-Process vmwp -ErrorAction SilentlyContinue | ForEach-Object { "pid_$($_.Id)_" })
  $s = (Get-Counter $c -ErrorAction SilentlyContinue).CounterSamples
  $v = foreach ($k in 'adapter memory*dedicated', 'adapter memory*shared', 'process memory*dedicated', 'process memory*shared') {
    $m = $s | Where-Object { $_.Path -like "*$k*" }
    if ($k -like 'process*') { $m = $m | Where-Object { $p = $_.Path; $vm | Where-Object { $p -like "*$_*" } } }
    [int](($m | Measure-Object CookedValue -Sum).Sum / 1MB)
  }
  [System.IO.File]::AppendAllText($Out, ((Get-Date).ToUniversalTime().ToString('HH:mm:ss') + ' ' + ($v -join ' ') + "`n"))
  Start-Sleep 9
}
