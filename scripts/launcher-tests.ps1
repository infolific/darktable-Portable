<#
.SYNOPSIS
  Tests the launcher's command line, including the RAW lookup, without
  starting darktable (uses the launcher's DARKTABLE_PORTABLE_DRYRUN hook).
.PARAMETER Launcher
  Path to darktablePortable.exe. darktablePortable-ThisFile.exe and
  darktablePortable-MatchingJPG.exe must be in the same folder.
#>
param([Parameter(Mandatory = $true)][string]$Launcher)

$ErrorActionPreference = "Stop"
$Launcher = (Resolve-Path $Launcher).Path

# not under %TEMP%: on some machines that path holds 8.3 short names, while the
# launcher reports the long names of the files it finds
$root = Join-Path (Split-Path -Parent $PSScriptRoot) ("build\launcher-test-" + [guid]::NewGuid().ToString("N").Substring(0, 8))
$pkg = Join-Path $root "Portable"
$photos = Join-Path $root "My Photos"
New-Item -ItemType Directory -Force -Path (Join-Path $pkg "App\darktable\bin"), (Join-Path $photos "Exports") | Out-Null
Copy-Item $Launcher (Join-Path $pkg "darktablePortable.exe")
Copy-Item (Join-Path (Split-Path -Parent $Launcher) "darktablePortable-ThisFile.exe") $pkg
Copy-Item (Join-Path (Split-Path -Parent $Launcher) "darktablePortable-MatchingJPG.exe") $pkg
Set-Content (Join-Path $pkg "App\darktable\bin\darktable.exe") "stand-in"
$exe = Join-Path $pkg "darktablePortable.exe"
$thisFileExe = Join-Path $pkg "darktablePortable-ThisFile.exe"
$jpgExe = Join-Path $pkg "darktablePortable-MatchingJPG.exe"
$ini = Join-Path $pkg "darktablePortable.ini"
$defaultIni = Join-Path $pkg "App\darktablePortable.default.ini"
Copy-Item (Join-Path (Split-Path -Parent $PSScriptRoot) "launcher\darktablePortable.default.ini") $defaultIni

function New-File($rel) { $p = Join-Path $photos $rel; Set-Content $p "x"; return $p }
$a_jpg   = New-File "IMG_A.jpg";  $a_raw = New-File "IMG_A.CR3"
$b_jpg   = New-File "IMG_B.JPG";  $b_raw = New-File "IMG_B.nef"           # lowercase RAW extension
$c_jpg   = New-File "Exports\IMG_C.jpg"; $c_raw = New-File "IMG_C.ARW"    # RAW in parent folder
$d_jpg   = New-File "IMG_D.png"                                            # no RAW anywhere
$e_raw   = New-File "IMG_E.RAF"                                            # RAW given directly
$f_jpg   = New-File "Exports\IMG_F.jpg"; $f_near = New-File "Exports\IMG_F.DNG"; $f_far = New-File "IMG_F.DNG"
$g_jpg   = New-File "IMG_G.jpg";  $g_raw1 = New-File "IMG_G.DNG"; $g_raw2 = New-File "IMG_G.CR2"  # list order decides
$h_png   = New-File "IMG_H.png";  $h_raw = New-File "IMG_H.dng"           # lowercase .png and .dng
$i_png   = New-File "2024.05.01 Shoot 007.png"; $i_raw = New-File "2024.05.01 Shoot 007.DNG"  # dots in the name
$j_png   = New-File "IMG_J.DNG.png"; $j_raw = New-File "IMG_J.DNG"        # preview named after the RAW file
$k_png   = New-File "Exports\IMG_K.PNG"; $k_raw = New-File "IMG_K.Dng"     # parent folder, mixed case
$l_jpg   = New-File "PXL_20261222_153658357.RAW-01.COVER.jpg"; $l_raw = New-File "PXL_20261222_153658357.RAW-02.ORIGINAL.dng"  # Pixel 11 Pro
$m_jpg   = New-File "Exports\PXL_20261222_160000001.RAW-01.COVER.jpg"; $m_raw = New-File "PXL_20261222_160000001.RAW-02.ORIGINAL.DNG"  # Pixel, parent
$n_jpg   = New-File "IMG_N.edit.jpg"; $n_exact = New-File "IMG_N.edit.CR3"; $n_base = New-File "IMG_N.other.CR3"  # exact name wins
$o_png   = New-File "2024.05.01 Shoot 008.png"                             # all-digit base: must not take Shoot 007's RAW
$p_jpg   = New-File "PXL_P.RAW-01.COVER.jpg"; $p_raw = New-File "PXL_P.dng"  # base name with only the RAW extension

$out = Join-Path $root "cmd.txt"
$env:DARKTABLE_PORTABLE_DRYRUN = $out
$failures = 0

function Opened([string[]]$launchArgs, [string]$program = $exe) {
  if (Test-Path $out) { Remove-Item $out }
  if ($launchArgs.Count -gt 0) {
    $quoted = $launchArgs | ForEach-Object { '"' + $_ + '"' }
    $p = Start-Process -FilePath $program -ArgumentList $quoted -Wait -PassThru
  } else {
    $p = Start-Process -FilePath $program -Wait -PassThru
  }
  $cmd = if (Test-Path $out) { [IO.File]::ReadAllText($out) } else { "" }
  if ($cmd -like "NO_JPG*") { return "<no JPG, exit $($p.ExitCode)>" }
  if ($cmd -like "NO_RAW*") { return "<no RAW, exit $($p.ExitCode)>" }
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
Check "first run makes darktablePortable.ini from the default" ((Test-Path $ini) -and
  ((Get-Content -Raw $ini) -eq (Get-Content -Raw $defaultIni))) $true
Set-Content $ini "[darktablePortable]`r`nExtraArgs=--my-own`r`n"
Set-Content $defaultIni "[darktablePortable]`r`nExtraArgs=--from-default`r`n"
$cmd = Opened @()
Check "an existing darktablePortable.ini is never replaced" (($cmd -match "--my-own") -and ($cmd -notmatch "--from-default")) $true
Remove-Item $ini
Copy-Item (Join-Path (Split-Path -Parent $PSScriptRoot) "launcher\darktablePortable.default.ini") $defaultIni
Check "lowercase RAW extension is found"       (Opened @($b_jpg)) $b_raw
Check "RAW in parent folder is found"          (Opened @($c_jpg)) $c_raw
Check "no RAW: darktable is not started"       (Opened @($d_jpg)) "<no RAW, exit 2>"
Check "RAW passed directly is kept"            (Opened @($e_raw)) $e_raw
Check "same folder wins over parent"           (Opened @($f_jpg)) $f_near
Check "extension list order decides (CR2 before DNG)" (Opened @($g_jpg)) $g_raw2
Check "PNG opens lowercase .dng"                (Opened @($h_png)) $h_raw
Check "dots in the file name"                   (Opened @($i_png)) $i_raw
Check "IMG.DNG.png opens IMG.DNG"               (Opened @($j_png)) $j_raw
Check "mixed-case PNG, RAW in parent folder"    (Opened @($k_png)) $k_raw
Check "Pixel .RAW-01.COVER.jpg opens .RAW-02.ORIGINAL.dng" (Opened @($l_jpg)) $l_raw
Check "Pixel cover in subfolder, RAW in parent"  (Opened @($m_jpg)) $m_raw
Check "exact name wins over base name"           (Opened @($n_jpg)) $n_exact
Check "all-digit base name is not used"          (Opened @($o_png)) "<no RAW, exit 2>"
Check "base name alone matches PXL_P.dng"        (Opened @($p_jpg)) $p_raw

# .xmp sidecars open the RAW file they belong to
$u_raw0 = New-File "photo-1234.raw00.dng"; $u_raw = New-File "photo-1234.raw01.dng"   # raw00 is another shot
$u_xmp = New-File "photo-1234.raw01.dng.xmp"; $u_xmp1 = New-File "photo-1234.raw01_01.dng.xmp"
$u_jpgxmp = New-File "photo-1234.raw01.jpg.xmp"; $u_lost = New-File "photo-1234.raw02.dng.xmp"
$v_raw = New-File "IMG_V_01.CR3"; $v_other = New-File "IMG_V.CR3"; $v_xmp = New-File "IMG_V_01.CR3.XMP"
$w_xmp = New-File "IMG_A.xmp"; $x_xmp = New-File "Exports\IMG_C_02.ARW.xmp"
Check "XMP opens its RAW"                         (Opened @($u_xmp)) $u_raw
Check "XMP of a numbered version opens the RAW"   (Opened @($u_xmp1)) $u_raw
Check "XMP of a JPG opens that JPG's RAW"         (Opened @($u_jpgxmp)) $u_raw
Check "XMP whose RAW is gone opens no other shot" (Opened @($u_lost)) "<no RAW, exit 2>"
Check "XMP of a photo whose own name ends in _01" (Opened @($v_xmp)) $v_raw
Check "XMP without the RAW extension in its name" (Opened @($w_xmp)) $a_raw
Check "XMP of a numbered version, RAW in parent"  (Opened @($x_xmp)) $c_raw

# case-sensitive folder, like a Cryptomator vault: IMG.DNG must not be assumed to find IMG.dng
$cs = Join-Path $root "CaseSensitive"
New-Item -ItemType Directory -Force -Path $cs | Out-Null
& fsutil.exe file setCaseSensitiveInfo $cs enable 2>&1 | Out-Host
if ($LASTEXITCODE -eq 0) {
  $cs_jpg = Join-Path $cs "PXL_20261009_204739541.jpg"; Set-Content $cs_jpg "x"
  $cs_raw = Join-Path $cs "PXL_20261009_204739541.dng"; Set-Content $cs_raw "x"
  Check "case-sensitive folder: .jpg finds lowercase .dng" (Opened @($cs_jpg)) $cs_raw
} else { Write-Host "skip case-sensitive folders not available here" }

$short = (New-Object -ComObject Scripting.FileSystemObject).GetFile($h_png).ShortPath
if ($short -ne $h_png) { Check "8.3 short path of the PNG still finds the RAW" (Opened @($short)) $h_raw }
else { Write-Host "skip 8.3 short names are off on this drive" }

$cmd = Opened @()
if ($cmd -match '--library :memory:' -and $cmd -match 'write_sidecar_files=on import' -and $cmd -match '--configdir') {
  Write-Host "ok   no arguments: portable options present"
} else { Write-Host "FAIL no arguments: $cmd"; $failures++ }

$cmd = Opened @($a_jpg, $d_jpg, $e_raw)
if ($cmd -match [regex]::Escape($a_raw) -and $cmd -match [regex]::Escape($e_raw) -and $cmd -notmatch [regex]::Escape($d_jpg)) {
  Write-Host "ok   several files: RAWs swapped in, the PNG without RAW left out"
} else { Write-Host "FAIL several files: $cmd"; $failures++ }

if ($cmd -match "require\('darktable_portable'\)") { Write-Host "ok   Lua inbox script is loaded" }
else { Write-Host "FAIL --luacmd missing: $cmd"; $failures++ }

# darktable already running: the photo goes to the running instance
$env:DARKTABLE_PORTABLE_TEST_RUNNING = "1"
$cmd = Opened @($c_jpg, $a_jpg)
Remove-Item Env:DARKTABLE_PORTABLE_TEST_RUNNING
$lines = $cmd -split "`n"
if ($lines[0] -eq "HANDOFF" -and $lines[1] -ieq $c_raw -and $lines[2] -ieq $a_raw) {
  Write-Host "ok   already running: RAWs are handed to the running darktable"
} else { Write-Host "FAIL hand-off: $cmd"; $failures++ }

# darktablePortable-ThisFile.exe: same settings, but never swaps in a RAW
"[darktablePortable]`r`nOpenRaw=yes`r`nExtraArgs=--shared-ini`r`n" | Set-Content -Encoding unicode $ini
Check "this file: JPG stays the JPG, RAW next to it" (Opened @($a_jpg) $thisFileExe) $a_jpg
Check "this file: JPG stays the JPG, RAW in parent"  (Opened @($c_jpg) $thisFileExe) $c_jpg
Check "this file: PNG without a RAW is opened"       (Opened @($d_jpg) $thisFileExe) $d_jpg
Check "this file: RAW is opened"                     (Opened @($e_raw) $thisFileExe) $e_raw
Check "this file: uses the same .ini and Data folder" (((Opened @() $thisFileExe) -eq (Opened @())) -and
  ((Opened @()) -match "--shared-ini")) $true
Check "the main launcher still opens the RAW"        (Opened @($a_jpg)) $a_raw
$env:DARKTABLE_PORTABLE_TEST_RUNNING = "1"
$lines = (Opened @($c_jpg, $a_jpg) $thisFileExe) -split "`n"
Remove-Item Env:DARKTABLE_PORTABLE_TEST_RUNNING
Check "this file: JPGs are handed to the running darktable" ($lines -join "|") "HANDOFF|$c_jpg|$a_jpg"
Check "this file: name shown by Windows" (Get-Item $thisFileExe).VersionInfo.FileDescription "darktable Portable (this file)"

# darktablePortable-MatchingJPG.exe: the reverse lookup. OpenRaw=no must not switch it off.
"[darktablePortable]`r`nOpenRaw=no`r`n" | Set-Content -Encoding unicode $ini
New-Item -ItemType Directory -Force -Path (Join-Path $photos "RAW"), (Join-Path $photos "Web") | Out-Null
$q_raw = New-File "IMG_Q.CR3"; $q_jpeg = New-File "IMG_Q.jpeg"
$r_raw = New-File "RAW\IMG_R.NEF"; $r_jpg = New-File "IMG_R.JPG"
$s_raw = New-File "IMG_S.DNG"; $s_jpg = New-File "IMG_S.DNG.jpg"
$t_raw = New-File "IMG_T.DNG"; $t_web = New-File "Web\IMG_T.jpg"; $t_exp = New-File "Exports\IMG_T.jpg"
Check "matching JPG: RAW opens JPG in same folder"     (Opened @($a_raw) $jpgExe) $a_jpg
Check "matching JPG: .jpeg is found"                   (Opened @($q_raw) $jpgExe) $q_jpeg
Check "matching JPG: JPG in a folder inside"           (Opened @($c_raw) $jpgExe) $c_jpg
Check "matching JPG: first inside folder by name wins" (Opened @($t_raw) $jpgExe) $t_exp
Check "matching JPG: JPG in parent folder"             (Opened @($r_raw) $jpgExe) $r_jpg
Check "matching JPG: Pixel ORIGINAL.dng opens COVER.jpg" (Opened @($l_raw) $jpgExe) $l_jpg
Check "matching JPG: IMG.DNG opens IMG.DNG.jpg"        (Opened @($s_raw) $jpgExe) $s_jpg
Check "matching JPG: a JPG is opened as it is"         (Opened @($b_jpg) $jpgExe) $b_jpg
Check "matching JPG: none found, darktable not started" (Opened @($e_raw) $jpgExe) "<no JPG, exit 2>"
$env:DARKTABLE_PORTABLE_TEST_RUNNING = "1"
$lines = (Opened @($c_raw, $a_raw) $jpgExe) -split "`n"
Remove-Item Env:DARKTABLE_PORTABLE_TEST_RUNNING
Check "matching JPG: JPGs are handed to the running darktable" ($lines -join "|") "HANDOFF|$c_jpg|$a_jpg"
Check "matching JPG: name shown by Windows" (Get-Item $jpgExe).VersionInfo.FileDescription "darktable Portable (matching JPG)"

"[darktablePortable]`r`nOpenRaw=no`r`n" | Set-Content -Encoding unicode $ini
Check "OpenRaw=no keeps the JPG"               (Opened @($a_jpg)) $a_jpg

"[darktablePortable]`r`nRawExtensions=.DNG .CR2`r`n" | Set-Content -Encoding unicode $ini
Check "RawExtensions from the .ini are used"   (Opened @($g_jpg)) $g_raw1

"[darktablePortable]`r`nLibrary=portable`r`n" | Set-Content -Encoding unicode $ini
$cmd = Opened @()
if ($cmd -notmatch ':memory:') { Write-Host "ok   Library=portable drops --library :memory:" }
else { Write-Host "FAIL Library=portable: $cmd"; $failures++ }

Remove-Item Env:DARKTABLE_PORTABLE_DRYRUN
Remove-Item -Recurse -Force $root
if ($failures) { Write-Host "$failures test(s) failed"; exit 1 }
Write-Host "all launcher tests passed"
