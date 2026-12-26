<#
.SYNOPSIS
  Starts darktable Portable once and checks that it kept its files inside the
  portable folder.

.DESCRIPTION
  Starts darktable through the launcher, waits until it has opened its
  databases, closes it, then checks:
    - darktable created its databases in Data\config and wrote its log to Data\home
    - Data\tmp was emptied when darktable closed
    - nothing appeared in the usual per-user darktable folders on this PC

  Run on a clean machine (such as a CI runner) so leftovers from a normal
  darktable install don't confuse the result.

.PARAMETER Package
  The darktablePortable folder to test.
#>
param(
  [Parameter(Mandatory = $true)][string]$Package,
  [int]$TimeoutSeconds = 180
)

$ErrorActionPreference = "Stop"
$Package = (Resolve-Path $Package).Path
$launcher = Join-Path $Package "darktablePortable.exe"
$failures = @()

# Folders a normally installed darktable (and the libraries it uses) write to.
$outside = @(
  (Join-Path $env:LOCALAPPDATA "darktable"),
  (Join-Path $env:LOCALAPPDATA "Microsoft\Windows\INetCache\darktable"),
  (Join-Path $env:LOCALAPPDATA "Microsoft\Windows\INetCache\gmic"),
  (Join-Path $env:LOCALAPPDATA "lensfun"),
  (Join-Path $env:LOCALAPPDATA "recently-used.xbel"),
  (Join-Path $env:USERPROFILE "Documents\Darktable"),
  (Join-Path $env:APPDATA "darktable")
)
$before = @{}
foreach ($p in $outside) { $before[$p] = Test-Path $p }

Write-Host "starting $launcher"
$proc = Start-Process -FilePath $launcher -PassThru
$dataDb = Join-Path $Package "Data\config\data.db"
$deadline = (Get-Date).AddSeconds($TimeoutSeconds)
while (-not (Test-Path $dataDb) -and -not $proc.HasExited -and (Get-Date) -lt $deadline) { Start-Sleep -Seconds 2 }
if (Test-Path $dataDb) {
  Write-Host "darktable created Data\config\data.db; letting it finish starting"
  Start-Sleep -Seconds 20

  # A second launch with a photo should hand it to this darktable (via the Lua
  # inbox script) instead of starting another one.
  Add-Type -AssemblyName System.Drawing
  $png = Join-Path $env:RUNNER_TEMP "handoff-test.png"
  if (-not $env:RUNNER_TEMP) { $png = Join-Path ([IO.Path]::GetTempPath()) "handoff-test.png" }
  $bmp = New-Object System.Drawing.Bitmap 64, 48
  $bmp.Save($png, [System.Drawing.Imaging.ImageFormat]::Png); $bmp.Dispose()
  # there is no RAW for a generated PNG, so send it with the launcher that opens
  # the file itself; this also checks that both share one running darktable
  $second = Start-Process -FilePath (Join-Path $Package "darktablePortable-ThisFile.exe") -ArgumentList ('"' + $png + '"') -PassThru
  if (-not $second.WaitForExit(30000)) { $failures += "second launch did not return" }
  elseif ($second.ExitCode -ne 0) { $failures += "second launch exited with $($second.ExitCode)" }
  $inbox = Join-Path $Package "Data\tmp\open-requests.txt"
  $picked = $false
  for ($i = 0; $i -lt 30; $i++) {
    if (-not (Test-Path $inbox) -and -not (Test-Path "$inbox.work")) { $picked = $true; break }
    Start-Sleep -Seconds 1
  }
  if ($picked) { Write-Host "running darktable picked up the photo from the second launch" }
  else { $failures += "running darktable did not pick up the photo sent by a second launch (Lua inbox script not running?)" }
  if ((Get-Process darktable -ErrorAction SilentlyContinue | Measure-Object).Count -gt 1) {
    $failures += "a second darktable was started"
  }
} else {
  $failures += "darktable did not create Data\config\data.db within $TimeoutSeconds s"
}

# Ask darktable to close normally first, so it writes darktablerc on exit.
$dt = Get-Process darktable -ErrorAction SilentlyContinue
foreach ($p in $dt) { [void]$p.CloseMainWindow() }
if (-not $proc.WaitForExit(30000)) {
  Write-Host "darktable did not close on request; stopping it"
  Get-Process darktable -ErrorAction SilentlyContinue | Stop-Process -Force
  if (-not $proc.WaitForExit(30000)) {
    $proc | Stop-Process -Force
    $failures += "launcher did not exit after darktable was closed"
  }
}

$log = Join-Path $Package "Data\home\Documents\Darktable\darktable-log.txt"
if (Test-Path $log) {
  Write-Host "---- darktable-log.txt ----"
  Get-Content $log | Select-Object -First 60 | ForEach-Object { Write-Host $_ }
  Write-Host "---------------------------"
} else {
  $failures += "no darktable-log.txt in Data\home (HOME was not redirected, or darktable did not start)"
}

foreach ($d in "Data\config", "Data\cache", "Data\tmp", "Data\home", "Data\xdg\config", "Data\xdg\cache", "Data\xdg\data") {
  if (-not (Test-Path (Join-Path $Package $d))) { $failures += "missing $d" }
}
$leftInTmp = Get-ChildItem -Force (Join-Path $Package "Data\tmp") -ErrorAction SilentlyContinue
if ($leftInTmp) { $failures += "Data\tmp was not emptied: $($leftInTmp.Name -join ', ')" }

foreach ($p in $outside) {
  if (-not $before[$p] -and (Test-Path $p)) { $failures += "written outside the portable folder: $p" }
}

Write-Host "Data folder after the run:"
Get-ChildItem -Recurse -Force (Join-Path $Package "Data") | Select-Object -First 80 |
  ForEach-Object { Write-Host "  $($_.FullName.Substring($Package.Length + 1))" }

if ($failures) {
  $failures | ForEach-Object { Write-Host "FAIL: $_" }
  exit 1
}
Write-Host "PASS: darktable Portable kept its files inside $Package"
