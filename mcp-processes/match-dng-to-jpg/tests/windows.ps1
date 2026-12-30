# Runs the package with its own Python and the real darktable 5.8 for Windows.
param([string]$Zip, [string]$Photos, [string]$Kobold)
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
# a "file" option only has to name a file here: KoboldCpp isn't started
$photosHere = Join-Path $w "my photos"; New-Item -ItemType Directory -Force $photosHere | Out-Null
"PXL_1.RAW-01.COVER.jpg", "PXL_1.RAW-02.ORIGINAL.dng" | ForEach-Object { New-Item -ItemType File (Join-Path $photosHere $_) | Out-Null }
$script = Join-Path $app "match-dng-to-jpg.py"; $data = Join-Path $w "data & settings"
& $py $script --working-folder-path $data --photo-folder-path $photosHere --darktable-mcp-file-path $mcp --koboldcpp-file-path $py --model-file-path $py --vision-model-file-path $py --preview FALSE --start-koboldcpp FALSE
if ($LASTEXITCODE) { throw "match-dng-to-jpg.py failed" }
$given = (Get-Content -Raw (Join-Path $data "mcp.json") | ConvertFrom-Json).mcpServers."match-dng-to-jpg"
if ((Resolve-Path $given.command).Path -ne (Resolve-Path $py).Path) { throw "not the package's Python: $($given.command)" }
foreach ($a in "--working-folder-path=$data", "--photo-folder-path=$photosHere", "--darktable-mcp-file-path=$mcp") { if ($given.args -notcontains $a) { throw "mcp.json lacks $a" } }
& $py $script --photo-folder-path $photosHere; if ($LASTEXITCODE -ne 2) { throw "missing options: exit code $LASTEXITCODE, not 2" }
$env:PYTHONUTF8 = "1"
$here = $PSScriptRoot
Copy-Item "$here\*.py" (New-Item -ItemType Directory -Force (Join-Path $app "tests"))
& $py -c "import sys,time; sys.path.insert(0, r'$w\mcp-processes\common'); from permission import ask_person; t=time.time(); assert ask_person('test', 'test', 2) is False and time.time()-t>1; print('PASS permission window times out as No')"; if ($LASTEXITCODE) { throw "window test" }
& $py (Join-Path $app "tests\check_agent.py") $Kobold $mcp $Photos; if ($LASTEXITCODE) { throw "agent test" }
& $py (Join-Path $app "tests\check_without_ai.py") $mcp $Photos; if ($LASTEXITCODE) { throw "test without the AI" }
& $py (Join-Path $app "tests\check_rules.py") $mcp $Photos full; if ($LASTEXITCODE) { throw "rules test" }
