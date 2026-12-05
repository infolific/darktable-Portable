<#
.SYNOPSIS
  Tests the launcher's command line, including the RAW lookup, without
  starting darktable (uses the launcher's DARKTABLE_PORTABLE_DRYRUN hook).
.PARAMETER Launcher
  Path to DarktablePortable.exe.
#>
param([Parameter(Mandatory = $true)][string]$Launcher)

$ErrorActionPreference = "Stop"
$Launcher = (Resolve-Path $Launcher).Path

$root = Join-Path ([IO.Path]::GetTempPath()) ("dtp-test-" + [guid]::NewGuid().ToString("N").Substring(0, 8))
$pkg = Join-Path $root "Portable"
$photos = Join-Path $root "My Photos"
New-Item -ItemType Directory -Force -Path (Join-Path $pkg "App\darktable\bin"), (Join-Path $photos "Exports") | Out-Null
Copy-Item $Launcher (Join-Path $pkg "DarktablePortable.exe")
Set-Content (Join-Path $pkg "App\darktable\bin\darktable.exe") "stand-in"
$exe = Join-Path $pkg "DarktablePortable.exe"
$ini = Join-Path $pkg "DarktablePortable.ini"

function New-File($rel) { $p = Join-Path $photos $rel; Set-Content $p "x"; return $p }
$a_jpg   = New-File "IMG_A.jpg";  $a_raw = New-File "IMG_A.CR3"
$b_jpg   = New-File "IMG_B.JPG";  $b_raw = New-File "IMG_B.nef"           # lowercase RAW extension
$c_jpg   = New-File "Exports\IMG_C.jpg"; $c_raw = New-File "IMG_C.ARW"    # RAW in parent folder
$d_jpg   = New-File "IMG_D.png"                                            # no RAW anywhere
$e_raw   = New-File "IMG_E.RAF"                                            # RAW given directly
$f_jpg   = New-File "Exports\IMG_F.jpg"; $f_near = New-File "Exports\IMG_F.DNG"; $f_far = New-File "IMG_F.DNG"
$g_jpg   = New-File "IMG_G.jpg";  $g_raw1 = New-File "IMG_G.DNG"; $g_raw2 = New-File "IMG_G.CR2"  # list order decides

$out = Join-Path $root "cmd.txt"
$env:DARKTABLE_PORTABLE_DRYRUN = $out
$failures = 0

function Opened([string[]]$launchArgs) {
  if (Test-Path $out) { Remove-Item $out }
  if ($launchArgs.Count -gt 0) {
    $quoted = $launchArgs | ForEach-Object { '"' + $_ + '"' }
    $p = Start-Process -FilePath $exe -ArgumentList $quoted -Wait -PassThru
  } else {
    $p = Start-Process -FilePath $exe -Wait -PassThru
  }
  $cmd = if (Test-Path $out) { [IO.File]::ReadAllText($out) } else { "" }
  if ($cmd -eq "NO_RAW") { return "<no RAW, exit $($p.ExitCode)>" }
  if ($p.ExitCode -ne 0) { return "<exit $($p.ExitCode)>" }
  if ($launchArgs.Count -ne 1) { return $cmd }
  $m = [regex]::Match($cmd, '"([^"]+)"\s*$')
  if ($m.Success) { return $m.Groups[1].Value }
  return $cmd
}

function Check($name, $actual, $expected) {
  if ($actual -ieq $expected) { Write-Host "ok   $name" }
  else { Write-Host "FAIL $name`n     expected: $expected`n     got:      $actual"; $script:failures++ }
}

Check "JPG opens RAW in same folder"           (Opened @($a_jpg)) $a_raw
Check "lowercase RAW extension is found"       (Opened @($b_jpg)) $b_raw
Check "RAW in parent folder is found"          (Opened @($c_jpg)) $c_raw
Check "no RAW: darktable is not started"       (Opened @($d_jpg)) "<no RAW, exit 2>"
Check "RAW passed directly is kept"            (Opened @($e_raw)) $e_raw
Check "same folder wins over parent"           (Opened @($f_jpg)) $f_near
Check "extension list order decides (CR2 before DNG)" (Opened @($g_jpg)) $g_raw2

$cmd = Opened @()
if ($cmd -match '--library :memory:' -and $cmd -match 'write_sidecar_files=on import' -and $cmd -match '--configdir') {
  Write-Host "ok   no arguments: portable options present"
} else { Write-Host "FAIL no arguments: $cmd"; $failures++ }

$cmd = Opened @($a_jpg, $b_jpg)
if ($cmd -match [regex]::Escape($a_jpg) -and $cmd -match [regex]::Escape($b_jpg)) {
  Write-Host "ok   two files are passed through unchanged"
} else { Write-Host "FAIL two files: $cmd"; $failures++ }

"[DarktablePortable]`r`nOpenRaw=no`r`n" | Set-Content -Encoding unicode $ini
Check "OpenRaw=no keeps the JPG"               (Opened @($a_jpg)) $a_jpg

"[DarktablePortable]`r`nRawExtensions=.DNG .CR2`r`n" | Set-Content -Encoding unicode $ini
Check "RawExtensions from the .ini are used"   (Opened @($g_jpg)) $g_raw1

"[DarktablePortable]`r`nLibrary=portable`r`n" | Set-Content -Encoding unicode $ini
$cmd = Opened @()
if ($cmd -notmatch ':memory:') { Write-Host "ok   Library=portable drops --library :memory:" }
else { Write-Host "FAIL Library=portable: $cmd"; $failures++ }

Remove-Item Env:DARKTABLE_PORTABLE_DRYRUN
Remove-Item -Recurse -Force $root
if ($failures) { Write-Host "$failures test(s) failed"; exit 1 }
Write-Host "all launcher tests passed"
