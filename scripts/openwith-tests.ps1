<#
.SYNOPSIS
  Tests packaging\OpenWith.ps1: registers a fake darktable Portable folder in
  HKCU, checks the keys and that no default app changed, then removes it.
  Meant for a throwaway machine (CI): it writes to the current user's registry.
#>
$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
$failures = 0
function Check($name, $ok) { if ($ok) { Write-Host "ok   $name" } else { Write-Host "FAIL $name"; $script:failures++ } }

$pkg = Join-Path $RepoRoot ("build\openwith-test-" + [guid]::NewGuid().ToString("N").Substring(0, 8) + "\darktable Portable")
New-Item -ItemType Directory -Force -Path (Join-Path $pkg "App") | Out-Null
Copy-Item (Join-Path $RepoRoot "packaging\OpenWith.ps1") (Join-Path $pkg "App")
Copy-Item (Join-Path $RepoRoot "launcher\darktablePortable.default.ini") (Join-Path $pkg "App")
$script = Join-Path $pkg "App\OpenWith.ps1"
$entries = [ordered]@{
  "darktablePortable.exe"          = "darktable Portable"
  "darktablePortable-ThisFile.exe" = "darktable Portable (this file)"
  "darktablePortable-MatchingJPG.exe" = "darktable Portable (matching JPG)"
}
foreach ($name in $entries.Keys) { Set-Content (Join-Path $pkg $name) "stand-in" }

$defaultBefore = (Get-ItemProperty "HKCU:\Software\Classes\.jpg" -ErrorAction SilentlyContinue).'(default)'

& powershell.exe -NoProfile -ExecutionPolicy Bypass -File $script
Check "add exits 0" ($LASTEXITCODE -eq 0)
foreach ($name in $entries.Keys) {
  $app = "HKCU:\Software\Classes\Applications\$name"
  $cmd = (Get-ItemProperty "$app\shell\open\command").'(default)'
  Check "${name}: open command points at it" ($cmd -eq "`"$(Join-Path $pkg $name)`" `"%1`"")
  Check "${name}: friendly name" ((Get-ItemProperty $app).FriendlyAppName -eq $entries[$name])
  foreach ($ext in ".dng", ".cr3", ".jpg", ".png") {
    Check "${name}: listed under Open with for $ext" (Test-Path "HKCU:\Software\Classes\$ext\OpenWithList\$name")
  }
}
$xmpKey = "HKCU:\Software\Classes\.xmp\OpenWithList"
Check "only darktablePortable.exe is listed for .xmp" ((Test-Path "$xmpKey\darktablePortable.exe") -and
  -not (Test-Path "$xmpKey\darktablePortable-ThisFile.exe") -and -not (Test-Path "$xmpKey\darktablePortable-MatchingJPG.exe"))
$defaultAfter = (Get-ItemProperty "HKCU:\Software\Classes\.jpg" -ErrorAction SilentlyContinue).'(default)'
Check "default app for .jpg unchanged" ($defaultBefore -eq $defaultAfter)

& powershell.exe -NoProfile -ExecutionPolicy Bypass -File $script -Remove
Check "remove exits 0" ($LASTEXITCODE -eq 0)
foreach ($name in $entries.Keys) {
  Check "${name}: application key removed" (-not (Test-Path "HKCU:\Software\Classes\Applications\$name"))
  foreach ($ext in ".dng", ".jpg") {
    Check "${name}: removed from Open with for $ext" (-not (Test-Path "HKCU:\Software\Classes\$ext\OpenWithList\$name"))
  }
}
Check "removed from Open with for .xmp" (-not (Test-Path "$xmpKey\darktablePortable.exe"))

Remove-Item -Recurse -Force (Split-Path -Parent $pkg)
if ($failures) { Write-Host "$failures check(s) failed"; exit 1 }
Write-Host "all Open with tests passed"
exit 0
