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
Set-Content (Join-Path $pkg "darktablePortable.exe") "stand-in"
Copy-Item (Join-Path $RepoRoot "packaging\OpenWith.ps1") (Join-Path $pkg "App")
Copy-Item (Join-Path $RepoRoot "launcher\darktablePortable.default.ini") (Join-Path $pkg "App")
$script = Join-Path $pkg "App\OpenWith.ps1"
$exe = Join-Path $pkg "darktablePortable.exe"
$app = "HKCU:\Software\Classes\Applications\darktablePortable.exe"

$defaultBefore = (Get-ItemProperty "HKCU:\Software\Classes\.jpg" -ErrorAction SilentlyContinue).'(default)'

& powershell.exe -NoProfile -ExecutionPolicy Bypass -File $script
Check "add exits 0" ($LASTEXITCODE -eq 0)
$cmd = (Get-ItemProperty "$app\shell\open\command").'(default)'
Check "open command points at the launcher" ($cmd -eq "`"$exe`" `"%1`"")
Check "friendly name" ((Get-ItemProperty $app).FriendlyAppName -eq "darktable Portable")
foreach ($ext in ".dng", ".cr3", ".jpg", ".png") {
  Check "listed under Open with for $ext" (Test-Path "HKCU:\Software\Classes\$ext\OpenWithList\darktablePortable.exe")
}
$defaultAfter = (Get-ItemProperty "HKCU:\Software\Classes\.jpg" -ErrorAction SilentlyContinue).'(default)'
Check "default app for .jpg unchanged" ($defaultBefore -eq $defaultAfter)

& powershell.exe -NoProfile -ExecutionPolicy Bypass -File $script -Remove
Check "remove exits 0" ($LASTEXITCODE -eq 0)
Check "application key removed" (-not (Test-Path $app))
foreach ($ext in ".dng", ".jpg") {
  Check "removed from Open with for $ext" (-not (Test-Path "HKCU:\Software\Classes\$ext\OpenWithList\darktablePortable.exe"))
}

Remove-Item -Recurse -Force (Split-Path -Parent $pkg)
if ($failures) { Write-Host "$failures check(s) failed"; exit 1 }
Write-Host "all Open with tests passed"
exit 0
