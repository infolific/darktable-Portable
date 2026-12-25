<#
.SYNOPSIS
  Checks that darktable-mcp.cmd starts darktable's MCP server and keeps its
  files inside the portable folder.

.DESCRIPTION
  Starts the server twice, the way MCP clients do:
    - by full path through cmd /c (Claude Desktop, Claude Code)
    - by the relative name in mcp.json, from the package folder (KoboldCpp)
  Each time it sends initialize and tools/list over stdin and checks the
  answers, then closes stdin and waits for the server to exit. Afterwards it
  checks that Data\mcp was created and nothing appeared in the usual per-user
  darktable folders on this PC.

  darktable-mcp only exists from darktable 5.8 on; with an older darktable the
  test is skipped.

.PARAMETER Package
  The darktablePortable folder to test.
#>
param(
  [Parameter(Mandatory = $true)][string]$Package,
  [int]$TimeoutSeconds = 300
)

$ErrorActionPreference = "Stop"
$Package = (Resolve-Path $Package).Path
$wrapper = Join-Path $Package "darktable-mcp.cmd"
$server = Join-Path $Package "App\darktable\bin\darktable-mcp.exe"
$failures = @()

if (-not (Test-Path $wrapper)) { throw "missing $wrapper" }
if (-not (Test-Path (Join-Path $Package "mcp.json"))) { throw "missing mcp.json" }
if (-not (Test-Path $server)) {
  Write-Host "SKIPPED: $server not found (darktable-mcp needs darktable 5.8 or later)"
  exit 0
}

$cfg = Get-Content -Raw (Join-Path $Package "mcp.json") | ConvertFrom-Json
$entry = $cfg.mcpServers.darktable
if (-not $entry -or $entry.command -ne "darktable-mcp.cmd") { $failures += "mcp.json does not start darktable-mcp.cmd" }

$outside = @(
  (Join-Path $env:LOCALAPPDATA "darktable"),
  (Join-Path $env:LOCALAPPDATA "Microsoft\Windows\INetCache\darktable"),
  (Join-Path $env:LOCALAPPDATA "lensfun"),
  (Join-Path $env:USERPROFILE "Documents\Darktable"),
  (Join-Path $env:APPDATA "darktable")
)
$before = @{}
foreach ($p in $outside) { $before[$p] = Test-Path $p }

function Invoke-McpSession([string]$label, [string]$arguments, [string]$workDir) {
  $psi = New-Object System.Diagnostics.ProcessStartInfo
  $psi.FileName = "cmd.exe"
  $psi.Arguments = $arguments
  $psi.WorkingDirectory = $workDir
  $psi.UseShellExecute = $false
  $psi.RedirectStandardInput = $true
  $psi.RedirectStandardOutput = $true
  $psi.RedirectStandardError = $true
  $psi.CreateNoWindow = $true
  $proc = [System.Diagnostics.Process]::Start($psi)
  $stderr = $proc.StandardError.ReadToEndAsync()
  $problems = @()

  function Read-Answer([int]$id) {
    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    while ((Get-Date) -lt $deadline) {
      $task = $proc.StandardOutput.ReadLineAsync()
      $left = [int][Math]::Max(1, ($deadline - (Get-Date)).TotalMilliseconds)
      if (-not $task.Wait($left)) { return $null }
      $line = $task.Result
      if ($null -eq $line) { return $null }
      if (-not $line.Trim()) { continue }
      try { $msg = $line | ConvertFrom-Json } catch { $script:badLine = $line; return $null }
      if ($msg.id -eq $id) { return $msg }
    }
    return $null
  }

  try {
    $proc.StandardInput.WriteLine('{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"mcp-tests","version":"1"}}}')
    $proc.StandardInput.Flush()
    $init = Read-Answer 1
    if (-not $init) {
      $problems += "${label}: no answer to initialize"
    } elseif ($init.result.serverInfo.name -ne "darktable-mcp") {
      $problems += "${label}: unexpected initialize answer: $($init | ConvertTo-Json -Compress -Depth 5)"
    } else {
      $proc.StandardInput.WriteLine('{"jsonrpc":"2.0","method":"notifications/initialized"}')
      $proc.StandardInput.WriteLine('{"jsonrpc":"2.0","id":2,"method":"tools/list","params":{}}')
      $proc.StandardInput.Flush()
      $list = Read-Answer 2
      $names = @($list.result.tools | ForEach-Object { $_.name })
      if ($names -notcontains "list_modules") {
        $problems += "${label}: tools/list has no list_modules (got: $($names -join ', '))"
      } else {
        Write-Host "${label}: $($names.Count) tools"
      }
    }
  } finally {
    $proc.StandardInput.Close()
    if (-not $proc.WaitForExit(60000)) {
      $problems += "${label}: server did not exit after stdin closed"
      Stop-Process -Id $proc.Id -Force -ErrorAction SilentlyContinue
    }
  }
  if ($script:badLine) { $problems += "${label}: stdout carried something that is not JSON: $script:badLine"; $script:badLine = $null }
  if ($problems) {
    Write-Host "${label} stderr:"
    Write-Host $stderr.Result
  }
  return ,$problems
}

# --disable-opencl only makes start-up quicker on a runner without a GPU; it
# also checks that extra options reach darktable.
$failures += Invoke-McpSession "full path" "/d /c `"`"$wrapper`" --disable-opencl`"" $env:TEMP
$failures += Invoke-McpSession "mcp.json" "/d /c darktable-mcp.cmd --read-only --disable-opencl" $Package

foreach ($d in "Data\mcp\config", "Data\mcp\cache", "Data\mcp\tmp") {
  if (-not (Test-Path (Join-Path $Package $d))) { $failures += "missing $d" }
}
if (-not (Test-Path (Join-Path $Package "Data\mcp\config\darktablerc"))) { $failures += "no darktablerc in Data\mcp\config" }
foreach ($p in $outside) {
  if (-not $before[$p] -and (Test-Path $p)) { $failures += "written outside the portable folder: $p" }
}

if ($failures) {
  $failures | ForEach-Object { Write-Host "FAIL: $_" }
  exit 1
}
Write-Host "darktable-mcp tests passed"
