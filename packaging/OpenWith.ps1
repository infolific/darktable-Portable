<#
.SYNOPSIS
  Adds darktablePortable.exe to Windows' "Open with" list, or removes it.

.DESCRIPTION
  Writes only to your own part of the registry (HKEY_CURRENT_USER), needs no
  administrator rights, and never makes darktable Portable the default app for
  any file type: it only appears as a choice under "Open with".

  The registry stores the full path of darktablePortable.exe. If you move the
  folder or the drive gets a different letter, run AddToOpenWith.cmd again.

  Start it with AddToOpenWith.cmd or RemoveFromOpenWith.cmd in the
  darktable Portable folder.

.PARAMETER Remove
  Take darktable Portable out of the "Open with" list again.
#>
[CmdletBinding(PositionalBinding = $false)]
param([switch]$Remove)

$ErrorActionPreference = "Stop"

$PortableRoot = Split-Path -Parent $PSScriptRoot
$exe = Join-Path $PortableRoot "darktablePortable.exe"
$exeName = "darktablePortable.exe"
$classes = "HKCU:\Software\Classes"
$appKey = "$classes\Applications\$exeName"

# RAW types from darktablePortable.ini (so the list stays in step with the
# launcher), plus the exports and previews a photo manager tends to hand over.
$rawExts = ".ARW .CR2 .CR3 .NEF .ORF .RAF .DNG .SRW .RW2"
$ini = Join-Path $PortableRoot "darktablePortable.ini"
if (-not (Test-Path $ini)) { $ini = Join-Path $PortableRoot "App\darktablePortable.default.ini" }
if (Test-Path $ini) {
  $line = Get-Content $ini | Where-Object { $_ -match '^\s*RawExtensions\s*=' } | Select-Object -First 1
  if ($line) { $rawExts = ($line -split '=', 2)[1] }
}
$exts = @($rawExts -split '[\s,;]+' | Where-Object { $_ } | ForEach-Object { if ($_.StartsWith('.')) { $_ } else { ".$_" } }) +
        @(".jpg", ".jpeg", ".png", ".tif", ".tiff") |
  ForEach-Object { $_.ToLower() } | Select-Object -Unique

Add-Type -Namespace Win32 -Name Shell -MemberDefinition @'
[DllImport("shell32.dll")]
public static extern void SHChangeNotify(int eventId, uint flags, System.IntPtr item1, System.IntPtr item2);
'@
function Refresh-Explorer { [Win32.Shell]::SHChangeNotify(0x08000000, 0, [IntPtr]::Zero, [IntPtr]::Zero) } # SHCNE_ASSOCCHANGED

if ($Remove) {
  foreach ($ext in $exts) {
    $k = "$classes\$ext\OpenWithList\$exeName"
    if (Test-Path $k) { Remove-Item -Recurse -Force $k }
  }
  if (Test-Path $appKey) { Remove-Item -Recurse -Force $appKey }
  Refresh-Explorer
  Write-Host "darktable Portable was removed from the Open with list."
  exit 0
}

if (-not (Test-Path $exe)) {
  Write-Host "darktablePortable.exe not found next to the App folder ($exe)." -ForegroundColor Red
  exit 1
}

# The application itself: name, icon and how to pass it a file.
New-Item -Force -Path "$appKey\shell\open\command" | Out-Null
Set-ItemProperty -Path $appKey -Name "FriendlyAppName" -Value "darktable Portable"
New-Item -Force -Path "$appKey\DefaultIcon" | Out-Null
Set-ItemProperty -Path "$appKey\DefaultIcon" -Name "(default)" -Value "`"$exe`",0"
Set-ItemProperty -Path "$appKey\shell\open\command" -Name "(default)" -Value "`"$exe`" `"%1`""
New-Item -Force -Path "$appKey\SupportedTypes" | Out-Null
foreach ($ext in $exts) { Set-ItemProperty -Path "$appKey\SupportedTypes" -Name $ext -Value "" }

# Offer it under "Open with" for each type, without touching the default app.
foreach ($ext in $exts) {
  New-Item -Force -Path "$classes\$ext\OpenWithList\$exeName" | Out-Null
}
Refresh-Explorer

Write-Host "darktable Portable is now in the Open with list for:"
Write-Host ("  " + ($exts -join " "))
Write-Host ""
Write-Host "Right-click a photo, choose Open with, and pick darktable Portable."
Write-Host "Your default apps were not changed. If you move this folder, run AddToOpenWith.cmd again."
exit 0
