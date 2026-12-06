<#
.SYNOPSIS
  Updates darktable Portable from a new darktablePortable-<version>.zip
  without touching your settings.

.DESCRIPTION
  1. Checks that darktable isn't running and that the zip is a darktable
     Portable package.
  2. Backs up your settings (Data\config, Data\xdg and darktablePortable.ini)
     to Backups\<date>. Thumbnails and other caches are left out: darktable
     rebuilds them.
  3. Replaces the App folder and the files next to darktablePortable.exe with
     the new ones. Data and darktablePortable.ini are never touched.
  If anything fails, the old App folder is put back.

  Start it with Update.cmd: drag the new zip onto Update.cmd, or double-click
  Update.cmd and pick the zip.

.PARAMETER Zip
  The new darktablePortable-<version>.zip.

.PARAMETER Yes
  Don't ask for confirmation.
#>
[CmdletBinding(PositionalBinding = $false)]
param(
  [string]$Zip = "",
  [switch]$Yes
)

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"

$Root = Split-Path -Parent $PSScriptRoot
$stamp = Get-Date -Format "yyyyMMdd-HHmmss"

function Fail($msg) {
  Write-Host ""
  Write-Host "Not updated: $msg" -ForegroundColor Red
  exit 1
}
function Version-Of($appDir) {
  $f = Join-Path $appDir "darktable-version.txt"
  if (Test-Path $f) { return (Get-Content $f -TotalCount 1).Trim() }
  return "unknown version"
}

if (-not (Test-Path (Join-Path $Root "darktablePortable.exe"))) {
  Fail "this script must stay in the App folder of darktable Portable."
}

if (-not $Zip) {
  if ($Yes) { Fail "no zip given (-Zip)." }
  Add-Type -AssemblyName System.Windows.Forms
  $dlg = New-Object System.Windows.Forms.OpenFileDialog
  $dlg.Title = "Choose the new darktable Portable zip"
  $dlg.Filter = "darktable Portable zip (darktablePortable-*.zip)|darktablePortable-*.zip|Zip files (*.zip)|*.zip"
  if ($dlg.ShowDialog() -ne [System.Windows.Forms.DialogResult]::OK) { Write-Host "Nothing was changed."; exit 1 }
  $Zip = $dlg.FileName
}
$Zip = $Zip.Trim().Trim('"')
if (-not (Test-Path -PathType Leaf $Zip)) { Fail "there is no file at $Zip." }
$Zip = (Resolve-Path $Zip).Path

if (Get-Process darktable -ErrorAction SilentlyContinue) {
  Fail "darktable is running. Close it, then try again."
}

# Unpack next to the app (same drive, so the swap below is a quick rename).
$work = Join-Path $Root "_update-$stamp"
New-Item -ItemType Directory -Force -Path $work | Out-Null
try {
  Write-Host "Unpacking $Zip ..."
  Expand-Archive -Path $Zip -DestinationPath $work
  $new = Join-Path $work "darktablePortable"
  if (-not (Test-Path (Join-Path $new "darktablePortable.exe"))) {
    # a zip with the files at the top level instead of in a darktablePortable folder
    $new = $work
  }
  if (-not (Test-Path (Join-Path $new "darktablePortable.exe")) -or
      -not (Test-Path (Join-Path $new "App\darktable\bin\darktable.exe"))) {
    throw "the zip isn't a darktable Portable package (no darktablePortable.exe and App\darktable)."
  }
} catch {
  Remove-Item -Recurse -Force $work -ErrorAction SilentlyContinue
  Fail $_
}

$oldVersion = Version-Of (Join-Path $Root "App")
$newVersion = Version-Of (Join-Path $new "App")
Write-Host ""
Write-Host "  installed: $oldVersion"
Write-Host "  new:       $newVersion"
Write-Host "  your settings (Data folder and darktablePortable.ini) will be kept"
Write-Host ""
if (-not $Yes) {
  $answer = Read-Host "Update? (y/n)"
  if ($answer -notmatch '^(y|yes)$') {
    Remove-Item -Recurse -Force $work
    Write-Host "Nothing was changed."; exit 1
  }
}

# 1. Back up the settings. Caches are left out: darktable rebuilds them.
$backup = Join-Path $Root "Backups\$stamp"
New-Item -ItemType Directory -Force -Path $backup | Out-Null
foreach ($d in "Data\config", "Data\xdg") {
  $src = Join-Path $Root $d
  if (Test-Path $src) {
    $dst = Join-Path $backup $d
    New-Item -ItemType Directory -Force -Path (Split-Path -Parent $dst) | Out-Null
    Copy-Item -Recurse -Force $src $dst
  }
}
foreach ($f in "darktablePortable.ini", "DarktablePortable.ini") {
  $src = Join-Path $Root $f
  if ((Test-Path $src) -and -not (Test-Path (Join-Path $backup $f))) { Copy-Item $src $backup }
}
Write-Host "Backed up your settings to $backup"

# 2. Swap the App folder; keep the old one until everything else worked.
$appOld = Join-Path $Root "App.old-$stamp"
$rootFiles = Get-ChildItem -Force -File $new |
  Where-Object { $_.Name -notlike "darktablePortable.ini" -and $_.Name -notlike "DarktablePortable.ini" }
try {
  Rename-Item (Join-Path $Root "App") $appOld
  Move-Item (Join-Path $new "App") (Join-Path $Root "App")
  foreach ($f in $rootFiles) {
    # Update.cmd is running right now; cmd.exe has already read the line that
    # started this script, so replacing the file is safe.
    Copy-Item -Force $f.FullName $Root
  }
} catch {
  Write-Host "Update failed: $_" -ForegroundColor Red
  if (Test-Path $appOld) {
    if (Test-Path (Join-Path $Root "App")) { Remove-Item -Recurse -Force (Join-Path $Root "App") }
    Rename-Item $appOld "App"
    Write-Host "The previous version was put back."
  }
  Remove-Item -Recurse -Force $work -ErrorAction SilentlyContinue
  exit 1
}

Remove-Item -Recurse -Force $appOld -ErrorAction SilentlyContinue
Remove-Item -Recurse -Force $work -ErrorAction SilentlyContinue

# darktablePortable.ini is yours and stays as it is. New options appear in
# App\darktablePortable.default.ini; the launcher uses defaults for any you don't set.
Write-Host ""
Write-Host "Updated to $newVersion." -ForegroundColor Green
Write-Host "Your settings were kept. A backup is in $backup."
Write-Host "New options, if any, are listed in App\darktablePortable.default.ini."
exit 0
