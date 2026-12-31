<#
.SYNOPSIS
  Adds darktable Portable's three entries to Windows' "Open with" list, or removes it.

.DESCRIPTION
  Writes only to your own part of the registry (HKEY_CURRENT_USER), needs no
  administrator rights, and never makes darktable Portable the default app for
  any file type: it only appears as a choice under "Open with".

    darktable Portable                 darktablePortable.exe: opens the matching
                                       RAW file when given a JPG, PNG, TIFF or XMP
    darktable Portable (this file)     darktablePortable-ThisFile.exe: opens
                                       exactly the file you picked
    darktable Portable (matching JPG)  darktablePortable-MatchingJPG.exe: opens
                                       the JPG with the same name

  The registry stores the full path of these programs. If you move the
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
$classes = "HKCU:\Software\Classes"
$apps = @(
  @{ Exe = "darktablePortable.exe";             Name = "darktable Portable" },
  @{ Exe = "darktablePortable-ThisFile.exe";    Name = "darktable Portable (this file)" },
  @{ Exe = "darktablePortable-MatchingJPG.exe"; Name = "darktable Portable (matching JPG)" }
)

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
# .xmp sidecars only go to the launcher that finds their RAW file
function Get-AppExts($app) { if ($app.Exe -eq "darktablePortable.exe") { $exts + ".xmp" } else { $exts } }

Add-Type -Namespace Win32 -Name Shell -MemberDefinition @'
[DllImport("shell32.dll")]
public static extern void SHChangeNotify(int eventId, uint flags, System.IntPtr item1, System.IntPtr item2);
'@
function Refresh-Explorer { [Win32.Shell]::SHChangeNotify(0x08000000, 0, [IntPtr]::Zero, [IntPtr]::Zero) } # SHCNE_ASSOCCHANGED

if ($Remove) {
  foreach ($app in $apps) {
    foreach ($ext in (Get-AppExts $app)) {
      $k = "$classes\$ext\OpenWithList\$($app.Exe)"
      if (Test-Path $k) { Remove-Item -Recurse -Force $k }
    }
    $appKey = "$classes\Applications\$($app.Exe)"
    if (Test-Path $appKey) { Remove-Item -Recurse -Force $appKey }
  }
  Refresh-Explorer
  Write-Host "darktable Portable was removed from the Open with list."
  exit 0
}

foreach ($app in $apps) {
  $exe = Join-Path $PortableRoot $app.Exe
  if (-not (Test-Path $exe)) {
    Write-Host "$($app.Exe) not found next to the App folder ($exe)." -ForegroundColor Red
    exit 1
  }
}

foreach ($app in $apps) {
  $exe = Join-Path $PortableRoot $app.Exe
  $appKey = "$classes\Applications\$($app.Exe)"

  # The application itself: name, icon and how to pass it a file.
  New-Item -Force -Path "$appKey\shell\open\command" | Out-Null
  Set-ItemProperty -Path $appKey -Name "FriendlyAppName" -Value $app.Name
  New-Item -Force -Path "$appKey\DefaultIcon" | Out-Null
  Set-ItemProperty -Path "$appKey\DefaultIcon" -Name "(default)" -Value "`"$exe`",0"
  Set-ItemProperty -Path "$appKey\shell\open\command" -Name "(default)" -Value "`"$exe`" `"%1`""
  New-Item -Force -Path "$appKey\SupportedTypes" | Out-Null
  foreach ($ext in (Get-AppExts $app)) { Set-ItemProperty -Path "$appKey\SupportedTypes" -Name $ext -Value "" }

  # Offer it under "Open with" for each type, without touching the default app.
  foreach ($ext in (Get-AppExts $app)) {
    New-Item -Force -Path "$classes\$ext\OpenWithList\$($app.Exe)" | Out-Null
  }
}
Refresh-Explorer

Write-Host "darktable Portable is now in the Open with list for:"
Write-Host ("  " + ($exts -join " "))
Write-Host "  .xmp (darktable Portable only, to open the RAW file it belongs to)"
Write-Host ""
Write-Host "Right-click a photo, choose Open with, and pick:"
Write-Host "  darktable Portable                 to open the matching RAW file"
Write-Host "  darktable Portable (this file)     to open exactly that file"
Write-Host "  darktable Portable (matching JPG)  to open the matching JPG"
Write-Host "Your default apps were not changed. If you move this folder, run AddToOpenWith.cmd again."
exit 0
