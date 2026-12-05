<#
.SYNOPSIS
  Tests packaging\ImportSettings.ps1 against a fake portable folder and a fake
  older darktable setup, using Windows PowerShell 5.1 as users will.
#>
$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
$root = Join-Path ([IO.Path]::GetTempPath()) ("dtp-import-" + [guid]::NewGuid().ToString("N").Substring(0, 8))
$failures = 0
function Check($name, $ok) {
  if ($ok) { Write-Host "ok   $name" } else { Write-Host "FAIL $name"; $script:failures++ }
}
function Put($path, $text = "x") {
  New-Item -ItemType Directory -Force -Path (Split-Path -Parent $path) | Out-Null
  Set-Content -Path $path -Value $text
}

# fake darktable Portable folder, with settings already in it
$pkg = Join-Path $root "My Apps\DarktablePortable"
Put (Join-Path $pkg "DarktablePortable.exe") "stand-in"
New-Item -ItemType Directory -Force -Path (Join-Path $pkg "App") | Out-Null
Copy-Item (Join-Path $RepoRoot "packaging\ImportSettings.ps1") (Join-Path $pkg "App")
Put (Join-Path $pkg "Data\config\darktablerc") "old-portable-settings=1"

# fake semi-portable darktable, a few levels down
$old = Join-Path $root "PortableApps\darktablePortable\Data\settings"
Put (Join-Path $old "darktablerc") "plugins/darkroom/foo=1`r`ndatabase=D:\Somewhere\library.db`r`nui_last/theme=my-theme"
foreach ($f in "data.db", "user.css", "shortcutsrc", "luarc", "masks_group_presets.json",
               "themes\my-theme.css", "styles\Portrait.dtstyle", "lua\contrib\tool.lua",
               "library.db", "library.db-snp-20261201", "library-work.db", "data.db.lock",
               "library.db.lock", "data.db-pre-5.6.0", "data.db-journal") {
  Put (Join-Path $old $f)
}
# a decoy: some other program's data.db, no darktablerc
Put (Join-Path $root "Other\SomeApp\data.db")

# keep the test away from this machine's real AppData
$env:LOCALAPPDATA = Join-Path $root "LocalAppData"
$env:APPDATA = Join-Path $root "AppData"
New-Item -ItemType Directory -Force -Path $env:LOCALAPPDATA, $env:APPDATA | Out-Null

$script = Join-Path $pkg "App\ImportSettings.ps1"
& powershell.exe -NoProfile -ExecutionPolicy Bypass -File $script `
  -SearchIn ((Join-Path $root "PortableApps") + ";" + (Join-Path $root "Other")) -Yes
Check "search + import exits 0" ($LASTEXITCODE -eq 0)

$dest = Join-Path $pkg "Data\config"
foreach ($f in "darktablerc", "data.db", "user.css", "shortcutsrc", "luarc", "masks_group_presets.json",
               "themes\my-theme.css", "styles\Portrait.dtstyle", "lua\contrib\tool.lua") {
  Check "copied $f" (Test-Path (Join-Path $dest $f))
}
foreach ($f in "library.db", "library.db-snp-20261201", "library-work.db", "data.db.lock",
               "library.db.lock", "data.db-pre-5.6.0", "data.db-journal") {
  Check "skipped $f" (-not (Test-Path (Join-Path $dest $f)))
}
$rc = Get-Content (Join-Path $dest "darktablerc")
Check "darktablerc library reset to library.db" ($rc -contains "database=library.db")
Check "darktablerc other settings kept" ($rc -contains "ui_last/theme=my-theme")
$backup = Get-ChildItem (Join-Path $pkg "Data") -Directory -Filter "config-backup-*" | Select-Object -First 1
Check "old portable settings backed up" ($backup -and ((Get-Content (Join-Path $backup.FullName "darktablerc")) -contains "old-portable-settings=1"))
Check "source left untouched" ((Test-Path (Join-Path $old "library.db")) -and (Test-Path (Join-Path $old "darktablerc")))

# -Source given directly
Start-Sleep -Seconds 1   # backup folder names have one-second resolution
& powershell.exe -NoProfile -ExecutionPolicy Bypass -File $script -Source $old -Yes
Check "-Source import exits 0" ($LASTEXITCODE -eq 0)

# a folder that isn't darktable's
& powershell.exe -NoProfile -ExecutionPolicy Bypass -File $script -Source (Join-Path $root "Other\SomeApp") -Yes
Check "non-darktable folder is refused" ($LASTEXITCODE -ne 0)

Remove-Item -Recurse -Force $root
if ($failures) { Write-Host "$failures check(s) failed"; exit 1 }
Write-Host "all import tests passed"
exit 0   # the last check ran a failing import on purpose; its exit code must not leak
