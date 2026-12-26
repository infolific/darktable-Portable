<#
.SYNOPSIS
  Tests packaging\Update.ps1 with a real darktable Portable zip: an "old"
  install with personal settings is updated, and the settings must survive.
.PARAMETER Zip
  A darktablePortable-<version>.zip built by scripts\package.ps1.
#>
param([Parameter(Mandatory = $true)][string]$Zip)

$ErrorActionPreference = "Stop"
$Zip = (Resolve-Path $Zip).Path
$failures = 0
function Check($name, $ok) { if ($ok) { Write-Host "ok   $name" } else { Write-Host "FAIL $name"; $script:failures++ } }
function Run-Update($root, [string[]]$more) {
  & powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $root "App\Update.ps1") @more | Out-Host
  return $LASTEXITCODE
}

$base = Join-Path ([IO.Path]::GetTempPath()) ("dtp-update-" + [guid]::NewGuid().ToString("N").Substring(0, 8))
Expand-Archive -Path $Zip -DestinationPath $base
$root = Join-Path $base "darktablePortable"

Check "zip has no darktablePortable.ini" (-not (Test-Path (Join-Path $root "darktablePortable.ini")))
Check "zip has no Data folder" (-not (Test-Path (Join-Path $root "Data")))
Check "zip has the default ini" (Test-Path (Join-Path $root "App\darktablePortable.default.ini"))

# make it look like an older install that has been used
New-Item -ItemType Directory -Force -Path (Join-Path $root "Data\config\themes"), (Join-Path $root "Data\cache") | Out-Null
Set-Content (Join-Path $root "Data\config\darktablerc") "my-setting=1"
Set-Content (Join-Path $root "Data\config\themes\mine.css") "/* my theme */"
Set-Content (Join-Path $root "Data\cache\thumb.jpg") "x"
Set-Content (Join-Path $root "darktablePortable.ini") "[darktablePortable]`r`nOpenRaw=no`r`n"
Set-Content (Join-Path $root "App\darktable\left-over-from-old-version.dll") "x"
Set-Content (Join-Path $root "App\darktable-version.txt") "darktable 5.6.1"
Remove-Item (Join-Path $root "darktablePortable-*.exe")   # older versions had only one launcher

# a zip that isn't a darktable Portable package is refused
$bad = Join-Path $base "not-a-package.zip"
Compress-Archive -Path (Join-Path $root "Data\config\darktablerc") -DestinationPath $bad
Check "wrong zip is refused" ((Run-Update $root @("-Zip", $bad, "-Yes")) -ne 0)
Check "wrong zip: App untouched" (Test-Path (Join-Path $root "App\darktable\left-over-from-old-version.dll"))

# a file in App that can't be moved (in use): the update must roll back
$locked = [IO.File]::Open((Join-Path $root "App\darktable\left-over-from-old-version.dll"), 'Open', 'Read', 'None')
$code = Run-Update $root @("-Zip", $Zip, "-Yes")
$locked.Close()
Check "update with a file in use fails" ($code -ne 0)
Check "  ... and the old App is still in place" ((Test-Path (Join-Path $root "App\darktable\bin\darktable.exe")) -and
  ((Get-Content (Join-Path $root "App\darktable-version.txt")) -eq "darktable 5.6.1"))
Start-Sleep -Seconds 1   # backup folders are named to the second

# the real update
Check "update exits 0" ((Run-Update $root @("-Zip", $Zip, "-Yes")) -eq 0)
Check "darktablerc kept" ((Get-Content (Join-Path $root "Data\config\darktablerc")) -eq "my-setting=1")
Check "theme kept" (Test-Path (Join-Path $root "Data\config\themes\mine.css"))
Check "darktablePortable.ini kept" ((Get-Content -Raw (Join-Path $root "darktablePortable.ini")) -match "OpenRaw=no")
Check "App replaced (old leftover gone)" (-not (Test-Path (Join-Path $root "App\darktable\left-over-from-old-version.dll")))
Check "new darktable in place" (Test-Path (Join-Path $root "App\darktable\bin\darktable.exe"))
Check "version file is the new one" ((Get-Content (Join-Path $root "App\darktable-version.txt") -TotalCount 1) -ne "darktable 5.6.1")
Check "launcher and helpers in place" ((Test-Path (Join-Path $root "darktablePortable.exe")) -and
  (Test-Path (Join-Path $root "darktablePortable-ThisFile.exe")) -and
  (Test-Path (Join-Path $root "darktablePortable-MatchingJPG.exe")) -and (Test-Path (Join-Path $root "Update.cmd")))
$backups = @(Get-ChildItem (Join-Path $root "Backups") -Directory)
Check "settings backed up" ($backups | Where-Object {
  (Test-Path (Join-Path $_.FullName "Data\config\darktablerc")) -and (Test-Path (Join-Path $_.FullName "darktablePortable.ini")) })
Check "cache not in the backup" (-not ($backups | Where-Object { Test-Path (Join-Path $_.FullName "Data\cache") }))
Check "no temporary folders left" (-not (Get-ChildItem $root -Directory | Where-Object { $_.Name -like "App.old-*" -or $_.Name -like "_update-*" }))

Remove-Item -Recurse -Force $base
if ($failures) { Write-Host "$failures check(s) failed"; exit 1 }
Write-Host "all update tests passed"
exit 0
