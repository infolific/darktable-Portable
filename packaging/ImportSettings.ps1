<#
.SYNOPSIS
  Copies your settings from another darktable (installed, PortableApps.com or
  a home-made portable setup) into darktable Portable.

.DESCRIPTION
  Copies everything in the other darktable's settings folder into
  Data\config, except the photo library and temporary files:

    copied   darktablerc (preferences), data.db (module presets, styles, tags,
             module groups), user.css and themes\, styles\, shortcutsrc
             (keyboard shortcuts), lua\ and luarc, watermarks\, color\ (ICC
             profiles), masks presets and anything else darktable keeps there
    skipped  library.db and workspace libraries (photo library and edit
             history), database snapshots and backups, lock files

  The current portable settings are moved to Data\config-backup-<date> first,
  so the import can be undone by renaming that folder back to config.

  Start it with ImportSettings.cmd in the darktable Portable folder.

.PARAMETER Source
  The other darktable's settings folder (the one holding darktablerc and
  data.db). Skips the search.

.PARAMETER SearchIn
  Top-level folders to search for darktable settings folders, for example
  D:\PortableApps; separate two folders with a semicolon. Without it (and without -Source) the script asks for up to
  two. %LOCALAPPDATA%\darktable is always checked. You then pick one of the
  folders found.

.PARAMETER Yes
  Don't ask anything: import without confirmation, and when searching, use the
  one settings folder found (fails if there are none or several).
#>
[CmdletBinding(PositionalBinding = $false)]
param(
  [string]$Source = "",
  [string[]]$SearchIn = @(),
  [switch]$Yes
)

$ErrorActionPreference = "Stop"

function Fail($msg) {
  Write-Host ""
  Write-Host "Not imported: $msg" -ForegroundColor Red
  exit 1
}

$PortableRoot = Split-Path -Parent $PSScriptRoot
$Dest = Join-Path $PortableRoot "Data\config"
$DestFull = [IO.Path]::GetFullPath($Dest).TrimEnd('\')

# darktable's settings folder always has darktablerc; data.db alone is too common a name
function Is-ConfigDir($dir) { Test-Path (Join-Path $dir "darktablerc") }

# "-SearchIn a;b" from ImportSettings.cmd arrives as one string
$SearchIn = @($SearchIn | ForEach-Object { $_ -split ';' } | ForEach-Object { $_.Trim().Trim('"') } | Where-Object { $_ })

if (-not $Source) {
  if (-not $SearchIn -and -not $Yes) {
    Write-Host "Where should I look for your old darktable settings?"
    Write-Host "Enter up to two top-level folders to search (for example D:\PortableApps)."
    Write-Host "Press Enter on an empty line to skip. %LOCALAPPDATA%\darktable is always checked."
    $SearchIn = @()
    foreach ($n in 1, 2) {
      $f = (Read-Host "Folder $n").Trim().Trim('"')
      if (-not $f) { break }
      $SearchIn += $f
    }
    Write-Host ""
  }

  $found = New-Object System.Collections.Generic.List[string]
  function Add-Found($dir) {
    $full = [IO.Path]::GetFullPath($dir).TrimEnd('\')
    if ($full -ieq $DestFull) { return }
    if ($full -like "$PortableRoot\Data\config-backup-*") { return }
    if (-not $found.Contains($full)) { $found.Add($full) }
  }
  foreach ($r in (Join-Path $env:LOCALAPPDATA "darktable"), (Join-Path $env:APPDATA "darktable")) {
    if ((Test-Path $r) -and (Is-ConfigDir $r)) { Add-Found $r }
  }
  foreach ($top in $SearchIn) {
    if (-not (Test-Path -PathType Container $top)) { Write-Host "  skipping $top (no such folder)"; continue }
    Write-Host "Searching $top ..."
    # darktablerc marks darktable's settings folder (data.db is too common a name)
    Get-ChildItem -Path $top -Recurse -Depth 8 -Force -File -ErrorAction SilentlyContinue |
      Where-Object { $_.Name -ieq "darktablerc" } |
      ForEach-Object { Add-Found $_.DirectoryName }
  }
  Write-Host ""

  Write-Host "darktable settings folders found:"
  for ($i = 0; $i -lt $found.Count; $i++) {
    $d = $found[$i]
    $has = @("darktablerc", "data.db", "user.css", "themes", "styles", "shortcutsrc", "lua") |
      Where-Object { Test-Path (Join-Path $d $_) }
    $rc = Join-Path $d "darktablerc"
    $when = if (Test-Path $rc) { (Get-Item $rc).LastWriteTime.ToString("yyyy-MM-dd") } else { "?" }
    Write-Host ("  {0}. {1}" -f ($i + 1), $d)
    Write-Host ("       last used {0}; contains {1}" -f $when, ($has -join ", "))
  }
  if ($found.Count -eq 0) { Write-Host "  (none)" }
  Write-Host ""
  if ($Yes) {
    if ($found.Count -ne 1) { Fail "found $($found.Count) settings folders; with -Yes exactly one must be found, or use -Source." }
    $answer = "1"
  } else {
    Write-Host "Type a number, or paste the full path of the folder that holds darktablerc and data.db."
    $answer = (Read-Host "Import from").Trim().Trim('"')
  }
  if ($answer -match '^\d+$' -and [int]$answer -ge 1 -and [int]$answer -le $found.Count) {
    $Source = $found[[int]$answer - 1]
  } elseif ($answer) {
    $Source = $answer
  } else {
    Write-Host "Nothing was changed."; exit 1
  }
  Write-Host ""
}

Write-Host "darktable Portable: import settings"
Write-Host "  from: $Source"
Write-Host "  to:   $Dest"
Write-Host ""

if (-not (Test-Path (Join-Path $PortableRoot "DarktablePortable.exe"))) {
  Fail "this script must stay in the App folder of darktable Portable."
}
if (-not (Test-Path -PathType Container $Source)) {
  Fail "there is no folder at $Source."
}
if (-not (Is-ConfigDir $Source)) {
  Fail "$Source has no darktablerc, so it isn't a darktable settings folder."
}
if ((Resolve-Path $Source).Path.TrimEnd('\') -ieq $DestFull) {
  Fail "the source is the portable settings folder itself."
}

# darktable keeps data.db open while it runs; copying it then can give a broken copy.
if (Get-Process darktable -ErrorAction SilentlyContinue) {
  Fail "darktable is running. Close every darktable window (installed and portable), then try again."
}

# What is left out: the photo library (darktable Portable runs without one by
# default) and files that only make sense on the original PC or for one session.
$excluded = @(
  'library.db', 'library.db-*', 'library-*.db', 'library-*.db-*',
  '*.lock',
  '*-journal', '*-wal', '*-shm',
  '*-snp-*', '*-pre-*', '*.bak',
  'darktablerc-pre-*'
)
function Is-Excluded($name) {
  foreach ($pattern in $excluded) { if ($name -like $pattern) { return $true } }
  return $false
}

$items = Get-ChildItem -Force $Source | Where-Object { -not (Is-Excluded $_.Name) }
if (-not $items) { Fail "nothing to copy in $Source." }

Write-Host "Will copy:"
$items | ForEach-Object { Write-Host ("  " + $_.Name + $(if ($_.PSIsContainer) { "\" } else { "" })) }
$skipped = Get-ChildItem -Force $Source | Where-Object { Is-Excluded $_.Name }
if ($skipped) {
  Write-Host "Will skip (photo library, snapshots, locks):"
  $skipped | ForEach-Object { Write-Host "  $($_.Name)" }
}
Write-Host ""

$hasPortableSettings = (Test-Path $Dest) -and (Get-ChildItem -Force $Dest -ErrorAction SilentlyContinue)
if ($hasPortableSettings) {
  Write-Host "Your current portable settings will be moved to a backup folder first."
}
if (-not $Yes) {
  $answer = Read-Host "Import these settings? (y/n)"
  if ($answer -notmatch '^(y|yes)$') { Write-Host "Nothing was changed."; exit 1 }
}

if ($hasPortableSettings) {
  $backup = Join-Path $PortableRoot ("Data\config-backup-" + (Get-Date -Format "yyyyMMdd-HHmmss"))
  Move-Item $Dest $backup
  Write-Host "Backed up current portable settings to $backup"
}
New-Item -ItemType Directory -Force -Path $Dest | Out-Null

foreach ($item in $items) {
  if ($item.PSIsContainer) {
    Copy-Item -Recurse -Force $item.FullName (Join-Path $Dest $item.Name)
  } else {
    Copy-Item -Force $item.FullName $Dest
  }
}
# Files inside copied folders that shouldn't come along (e.g. Lua's git locks are fine, db locks aren't).
Get-ChildItem -Recurse -Force $Dest -Include *.lock -ErrorAction SilentlyContinue | Remove-Item -Force

# darktablerc may name a library elsewhere on the old PC ("database=D:\...\library.db").
# Point it back at the portable folder, for when Library=portable is used.
$rc = Join-Path $Dest "darktablerc"
if (Test-Path $rc) {
  $lines = [IO.File]::ReadAllLines($rc)
  $changed = $false
  for ($i = 0; $i -lt $lines.Count; $i++) {
    if ($lines[$i] -match '^database=(.*)$' -and $Matches[1] -ne 'library.db' -and $Matches[1] -ne ':memory:') {
      $lines[$i] = 'database=library.db'
      $changed = $true
    }
  }
  if ($changed) {
    [IO.File]::WriteAllLines($rc, $lines)
    Write-Host "Reset the library location in darktablerc to the portable folder."
  }
}

Write-Host ""
Write-Host "Done. Start darktable Portable to use your settings." -ForegroundColor Green
Write-Host "If the installed darktable is newer than this portable one, darktable Portable"
Write-Host "may not open the imported data.db; update darktable Portable, or restore the backup."
exit 0
