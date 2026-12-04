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
  The DarktablePortable folder to test.
#>
param(
  [Parameter(Mandatory = $true)][string]$Package,
  [int]$TimeoutSeconds = 180
)

$ErrorActionPreference = "Stop"
$Package = (Resolve-Path $Package).Path
$launcher = Join-Path $Package "DarktablePortable.exe"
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
