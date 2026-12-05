<#
.SYNOPSIS
  Scans files with Microsoft Defender and fails if any is flagged.
.NOTES
  GitHub's Windows runners have Defender's cloud protection off, so this
  catches signature-based detections only. Cloud machine-learning verdicts
  (names ending in "!ml") show up only on PCs with cloud protection on.
.PARAMETER Path
  One or more files to scan.
.PARAMETER ReportOnly
  Print the result without failing.
#>
param(
  [Parameter(Mandatory = $true)][string[]]$Path,
  [switch]$ReportOnly
)
$ErrorActionPreference = "Stop"
$mp = Join-Path $env:ProgramFiles "Windows Defender\MpCmdRun.exe"
if (-not (Test-Path $mp)) { Write-Host "Microsoft Defender not available; skipping scan"; exit 0 }

Write-Host "updating Defender signatures"
& $mp -SignatureUpdate | Out-Host
try {
  $s = Get-MpComputerStatus
  Write-Host "signatures $($s.AntivirusSignatureVersion), engine $($s.AMEngineVersion), real-time $($s.RealTimeProtectionEnabled)"
  $pref = Get-MpPreference
  Write-Host "cloud protection (MAPS) $($pref.MAPSReporting), sample submission $($pref.SubmitSamplesConsent)"
} catch { Write-Host "could not read Defender status: $_" }

$flagged = @()
foreach ($f in $Path) {
  $full = (Resolve-Path $f).Path
  $sha = (Get-FileHash -Algorithm SHA256 $full).Hash.ToLower()
  Write-Host "scanning $full ($sha)"
  & $mp -Scan -ScanType 3 -File $full -DisableRemediation | Out-Host
  # MpCmdRun exit codes: 0 = no threat, 2 = threat found
  if ($LASTEXITCODE -eq 2) { $flagged += $full; Write-Host "FLAGGED: $full" }
  elseif ($LASTEXITCODE -ne 0) { Write-Host "scan of $full ended with code $LASTEXITCODE" }
  else { Write-Host "clean: $full" }
}
if ($flagged -and -not $ReportOnly) { exit 1 }
exit 0
