<#
.SYNOPSIS
  Builds the darktable Portable zip from the official darktable installer.

.DESCRIPTION
  Runs on Windows. Meant for a throwaway machine such as a GitHub Actions
  runner: the official installer is run silently into a work folder, which also
  leaves its normal registry entries on the build machine. (innoextract cannot
  unpack the Inno Setup 6.7 installers darktable now ships.)

  The launchers (launcher\darktablePortable*.exe) must already be built with launcher\build-msvc.cmd.

.PARAMETER Version
  darktable version, for example 5.6.0. Defaults to the latest GitHub release.

.EXAMPLE
  pwsh scripts\package.ps1 -Version 5.6.0
#>
param(
  [string]$Version = ""
)

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"

$RepoRoot = Split-Path -Parent $PSScriptRoot
$Work = Join-Path $RepoRoot "build"
$Dist = Join-Path $RepoRoot "dist"
$Launchers = "darktablePortable.exe", "darktablePortable-ThisFile.exe", "darktablePortable-MatchingJPG.exe" |
  ForEach-Object { Join-Path $RepoRoot "launcher\$_" }

foreach ($l in $Launchers) {
  if (-not (Test-Path $l)) { throw "Launcher not built: $l (run launcher\build-msvc.cmd)" }
}

$headers = @{ "User-Agent" = "darktable-portable-build" }
if ($env:GITHUB_TOKEN) { $headers["Authorization"] = "Bearer $env:GITHUB_TOKEN" }

if (-not $Version) {
  $rel = Invoke-RestMethod -Headers $headers "https://api.github.com/repos/darktable-org/darktable/releases/latest"
  $Version = $rel.tag_name -replace '^release-', ''
}
if ($Version -notmatch '^\d+\.\d+(\.\d+)?$') { throw "Unexpected darktable version '$Version'" }
Write-Host "darktable version: $Version"

$tag = "release-$Version"
$installerName = "darktable-$Version-win64.exe"
$rel = Invoke-RestMethod -Headers $headers "https://api.github.com/repos/darktable-org/darktable/releases/tags/$tag"
$asset = $rel.assets | Where-Object { $_.name -eq $installerName } | Select-Object -First 1
if (-not $asset) { throw "Release $tag has no asset named $installerName" }

if (Test-Path $Work) { Remove-Item -Recurse -Force $Work }
New-Item -ItemType Directory -Force -Path $Work, $Dist | Out-Null

$installer = Join-Path $Work $installerName
Write-Host "downloading $($asset.browser_download_url)"
Invoke-WebRequest -Headers @{ "User-Agent" = "darktable-portable-build" } -Uri $asset.browser_download_url -OutFile $installer

$sha = (Get-FileHash -Algorithm SHA256 $installer).Hash.ToLower()
Write-Host "installer SHA-256: $sha"
# GitHub records a SHA-256 for each release asset; check it when present.
if ($asset.PSObject.Properties.Name -contains "digest" -and $asset.digest) {
  $expected = ($asset.digest -replace '^sha256:', '').ToLower()
  if ($expected -ne $sha) { throw "Installer checksum mismatch: expected $expected, got $sha" }
  Write-Host "checksum matches GitHub's record"
}

$sig = Get-AuthenticodeSignature $installer
Write-Host "installer signature: $($sig.Status) $($sig.SignerCertificate.Subject)"

$appDir = Join-Path $Work "darktablePortable\App\darktable"
Write-Host "installing into $appDir"
$installArgs = @(
  "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/SP-",
  "/CURRENTUSER", "/NOICONS", "/TASKS=""""",
  "/DIR=""$appDir""",
  "/LOG=""$(Join-Path $Work 'install.log')"""
)
$p = Start-Process -FilePath $installer -ArgumentList $installArgs -Wait -PassThru
if ($p.ExitCode -ne 0) { throw "Installer failed with exit code $($p.ExitCode)" }
if (-not (Test-Path (Join-Path $appDir "bin\darktable.exe"))) { throw "bin\darktable.exe missing after install" }

# Lua script that opens photos sent to an already running darktable.
$luaDir = Join-Path $appDir "share\darktable\lua"
New-Item -ItemType Directory -Force -Path $luaDir | Out-Null
Copy-Item (Join-Path $RepoRoot "packaging\darktable_portable.lua") $luaDir

# The installer's uninstaller is no use in a portable copy.
Get-ChildItem $appDir -Filter "unins*" | Remove-Item -Force

$pkg = Join-Path $Work "darktablePortable"
# no Data folder in the zip: the launcher creates it, and unpacking over an
# existing install then has nothing to put there
Copy-Item $Launchers $pkg
# only a default .ini: the launcher makes darktablePortable.ini from it on first run,
# so unpacking a new version over an old one never overwrites the user's settings
Copy-Item (Join-Path $RepoRoot "launcher\darktablePortable.default.ini") (Join-Path $pkg "App")
Copy-Item (Join-Path $RepoRoot "packaging\README.txt") $pkg
Copy-Item (Join-Path $RepoRoot "packaging\ImportSettings.cmd") $pkg
Copy-Item (Join-Path $RepoRoot "packaging\ImportSettings.ps1") (Join-Path $pkg "App")
Copy-Item (Join-Path $RepoRoot "packaging\AddToOpenWith.cmd") $pkg
Copy-Item (Join-Path $RepoRoot "packaging\RemoveFromOpenWith.cmd") $pkg
Copy-Item (Join-Path $RepoRoot "packaging\OpenWith.ps1") (Join-Path $pkg "App")
Copy-Item (Join-Path $RepoRoot "packaging\Update.cmd") $pkg
Copy-Item (Join-Path $RepoRoot "packaging\Update.ps1") (Join-Path $pkg "App")
Copy-Item (Join-Path $RepoRoot "packaging\darktable-mcp.cmd") $pkg
Copy-Item (Join-Path $RepoRoot "packaging\mcp.json") $pkg
@(
  "darktable $Version",
  "Installer: $($asset.browser_download_url)",
  "SHA-256: $sha"
) | Set-Content -Encoding utf8 (Join-Path $pkg "App\darktable-version.txt")

$zip = Join-Path $Dist "darktablePortable-$Version.zip"
if (Test-Path $zip) { Remove-Item $zip }
Compress-Archive -Path $pkg -DestinationPath $zip -CompressionLevel Optimal
$zipSha = (Get-FileHash -Algorithm SHA256 $zip).Hash.ToLower()
"$zipSha  darktablePortable-$Version.zip" | Set-Content -Encoding ascii "$zip.sha256"
Write-Host "done: $zip ($zipSha)"

if ($env:GITHUB_OUTPUT) {
  "version=$Version" | Out-File -Append -Encoding utf8 $env:GITHUB_OUTPUT
  "zip=$zip" | Out-File -Append -Encoding utf8 $env:GITHUB_OUTPUT
  "package=$pkg" | Out-File -Append -Encoding utf8 $env:GITHUB_OUTPUT
}
