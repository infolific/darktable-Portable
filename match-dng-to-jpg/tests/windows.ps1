# Runs the package the way Start.cmd does, with the real darktable 5.8 for Windows.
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
$app = Join-Path $w "Match DNG to JPG"; $py = Join-Path $app "python\python.exe"
# Start.cmd, with the test machine's paths
$c = Get-Content -Raw (Join-Path $app "Start.cmd")
foreach ($k in @{KOBOLD=$py; MODEL=$py; MMPROJ=$py; DTMCP=$mcp; DATA=(Join-Path $w "data & settings")}.GetEnumerator()) {
  $c = $c -replace "(?m)^set ""$($k.Key)=.*?""", ("set ""$($k.Key)=" + $k.Value.Replace('$','$$') + '"')
}
[IO.File]::WriteAllText((Join-Path $app "Start.cmd"), $c)
$env:MATCH_TEST = "1"; & (Join-Path $app "Start.cmd"); if ($LASTEXITCODE) { throw "Start.cmd failed" }
Get-Content (Join-Path $w "data & settings\mcp.json")
$env:PYTHONUTF8 = "1"
$here = $PSScriptRoot
Copy-Item "$here\*.py" (New-Item -ItemType Directory -Force (Join-Path $app "tests"))
& $py -c "import sys,time; sys.path.insert(0, r'$app\app'); import server; server.WAIT=2; t=time.time(); assert server.ask_person('test') is False and time.time()-t>1; print('PASS permission window times out as No')"; if ($LASTEXITCODE) { throw "window test" }
& $py (Join-Path $app "tests\test_agent.py") $Kobold $mcp $Photos; if ($LASTEXITCODE) { throw "agent test" }
& $py (Join-Path $app "tests\test_rules.py") $mcp $Photos full; if ($LASTEXITCODE) { throw "rules test" }
