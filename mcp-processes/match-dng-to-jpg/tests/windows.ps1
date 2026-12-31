# Runs the package with its own Python and the real darktable 5.8 for Windows.
param([string]$Zip, [string]$Photos, [string]$Pictures)
$ErrorActionPreference = "Stop"
$w = Join-Path $env:RUNNER_TEMP "match test"; New-Item -ItemType Directory -Force $w | Out-Null
$inst = Join-Path $w "dt.exe"
Invoke-WebRequest "https://github.com/darktable-org/darktable/releases/download/release-5.8.0/darktable-5.8.0-win64.exe" -OutFile $inst
$dt = Join-Path $w "darktable"
$p = Start-Process $inst -ArgumentList "/VERYSILENT","/SUPPRESSMSGBOXES","/NORESTART","/SP-","/CURRENTUSER","/NOICONS","/DIR=""$dt""" -Wait -PassThru
if ($p.ExitCode) { throw "darktable installer failed" }
$mcp = Join-Path $dt "bin\darktable-mcp.exe"
Expand-Archive $Zip $w
$app = Join-Path $w "mcp-processes\match-dng-to-jpg"; $py = Join-Path $w "mcp-processes\python\python.exe"
$photosHere = Join-Path $w "my photos"; New-Item -ItemType Directory -Force $photosHere | Out-Null
"PXL_1.RAW-01.COVER.jpg", "PXL_1.RAW-02.ORIGINAL.dng" | ForEach-Object { New-Item -ItemType File (Join-Path $photosHere $_) | Out-Null }
$script = Join-Path $app "match-dng-to-jpg.py"; $data = Join-Path $w "data & settings"
# the DNG is empty, so darktable can't open it: the run has to say so, with the package's own Python
& $py $script --working-folder-path $data --photo-folder-path $photosHere --darktable-mcp-file-path $mcp --preview FALSE; if ($LASTEXITCODE -ne 1) { throw "an empty DNG: exit code $LASTEXITCODE, not 1" }
if ((Get-Content -Raw (Join-Path $data "Match DNG to JPG report.csv")) -notmatch ",Failed,") { throw "the report doesn't tell that the photo failed" }
& $py $script --photo-folder-path $photosHere; if ($LASTEXITCODE -ne 2) { throw "missing options: exit code $LASTEXITCODE, not 2" }
# the window, opened as a script launcher does it, by another Python: it has to go on with the package's own
$p = Start-Process python -ArgumentList """$script""","--gui","TRUE","--working-folder-path","""$data""" -PassThru
$seen = $null; foreach ($i in 1..120) { $seen = Get-Process python | Where-Object { $_.MainWindowTitle -match "Match DNG" }; if ($seen -or $p.HasExited) { break }; Start-Sleep -Milliseconds 500 }
if (-not $seen) { throw "--gui TRUE opened no window" }
if ($seen.Path -ne $py) { throw "the window runs with $($seen.Path)" }
"PASS the window opens with the package's Python: $($seen.MainWindowTitle)"
$null = $seen.CloseMainWindow(); if (-not $p.WaitForExit(20000)) { throw "the window didn't close" }
$env:PYTHONUTF8 = "1"
$here = $PSScriptRoot
Copy-Item "$here\*.py" (New-Item -ItemType Directory -Force (Join-Path $app "tests"))
& $py -c "import sys,time; sys.path.insert(0, r'$w\mcp-processes\common'); from permission import ask_person; t=time.time(); assert ask_person('test', 'test', 2) is False and time.time()-t>1; print('PASS permission window times out as No')"; if ($LASTEXITCODE) { throw "window test" }
& $py (Join-Path $app "tests\check_window.py") $mcp $Photos $Pictures; if ($LASTEXITCODE) { throw "window matching test" }
& $py (Join-Path $app "tests\check_script.py") $mcp $Photos; if ($LASTEXITCODE) { throw "script test" }
& $py (Join-Path $app "tests\check_rules.py") $mcp $Photos full; if ($LASTEXITCODE) { throw "rules test" }
