darktable Portable
==================

Start darktable with darktablePortable.exe. Do not start
App\darktable\bin\darktable.exe directly: it would then use the normal
settings folders on this PC.

Requires Windows 10 or later, 64-bit.

Where things are kept
---------------------
Everything darktable keeps between sessions is in the Data folder:

  Data\config   settings (darktablerc), styles, presets and tags (data.db),
                Lua scripts, themes, watermarks, keyboard shortcuts
  Data\cache    thumbnails and compiled GPU (OpenCL) kernels; safe to delete
  Data\home     darktable-log.txt (in Documents\Darktable)
  Data\xdg      AI models, film data packs and other downloaded data
  Data\tmp      temporary files, emptied every time darktable starts and closes

To move or back up darktable Portable, copy the whole folder.

Adding darktable Portable to "Open with" (optional)
--------------------------------------------------
Double-click AddToOpenWith.cmd. Three entries then show up when you right-click a
photo (RAW, JPG, PNG or TIFF) and choose "Open with". The first one also shows up
for .xmp sidecar files:

  darktable Portable                 given a JPG, PNG, TIFF or XMP, opens the RAW
                                     file with the same name (see Editor-only
                                     mode)
  darktable Portable (this file)     opens exactly the file you picked
  darktable Portable (matching JPG)  given a RAW or other file, opens the JPG
                                     with the same name

They don't become the default app for anything, and the script only writes to
your own user settings (no administrator rights needed). Run it again if you
move this folder or the drive gets a different letter. RemoveFromOpenWith.cmd
takes them out again; run that before deleting this folder.

If you added darktable Portable to "Open with" before all three existed,
or before it was offered for .xmp files, run AddToOpenWith.cmd once more after updating.

Updating to a new version
-------------------------
Close darktable, then drag the new darktablePortable-<version>.zip onto
Update.cmd (or double-click Update.cmd and pick the zip). It:
  - backs up your settings (Data\config, Data\xdg and darktablePortable.ini)
    to Backups\<date>
  - replaces the App folder and the files next to darktablePortable.exe
  - never touches the Data folder or your darktablePortable.ini
  - puts the old version back if anything goes wrong

You can also unpack the new zip over this folder by hand: the zip contains no
Data folder and no darktablePortable.ini, so your settings stay as they are.
(Old files from the previous version may stay behind in App that way; Update.cmd
avoids that.)

darktablePortable.ini is yours to edit. It is made from
App\darktablePortable.default.ini the first time darktable Portable starts, and
new versions never overwrite it. New options, if any, appear in the default
file; delete darktablePortable.ini to start again from the defaults.

Builds before December 2026 were named DarktablePortable; your old settings
still work with the new name. If you used AddToOpenWith.cmd with an old build,
run RemoveFromOpenWith.cmd from it first, then AddToOpenWith.cmd from the new
one.

Bringing your settings over from another darktable
--------------------------------------------------
Close darktable, then double-click ImportSettings.cmd. It asks for up to two
folders to search (for example D:\PortableApps), lists the darktable settings
folders it finds (it always checks %LOCALAPPDATA%\darktable too), and copies
the one you pick into Data\config: preferences, module presets, styles, tags,
theme and user.css, keyboard shortcuts, Lua scripts and so on. It doesn't copy
the other darktable's photo library. Your current portable settings are moved
to Data\config-backup-<date> first; rename that folder back to config to undo.

Editor-only mode (the default)
------------------------------
darktable Portable is set up to be used as an image editor alongside another
photo manager. darktable's own photo library is kept in memory and thrown away
when darktable closes, so photos can be on any drive, under any drive letter.

Your edits are saved in a sidecar file next to each photo, for example
IMG_0001.CR3.xmp, and darktable reads it again the next time you open that
photo. The launcher keeps sidecar writing switched on in this mode, whatever
darktable's preferences say, so edits can't be lost that way.

To open a photo from your photo manager, set it to run:

  "<this folder>\darktablePortable.exe" "<photo path>"

If the photo manager sends a JPG or PNG (an export or preview), the launcher
opens the RAW file with the same name instead, for example IMG_0001.CR3. It
looks in the same folder first, then in the parent folder. If no RAW file has
exactly the same name, it tries the part of the name before the first dot, so
a Pixel phone's PXL_20261222_153658357.RAW-01.COVER.jpg opens
PXL_20261222_153658357.RAW-02.ORIGINAL.dng. (A name that is all digits before
the first dot, such as 2024.05.01 Shoot 008.png, is only matched exactly.)
If there is no RAW
file, darktable doesn't start and a message says which file it was looking for. The list of RAW extensions and an on/off
switch are in darktablePortable.ini.

An .xmp sidecar file opens the RAW file it belongs to: IMG_0001.CR3.xmp opens
IMG_0001.CR3, and so does IMG_0001_01.CR3.xmp, one of darktable's numbered
versions of the edit. An .xmp that names its RAW file never opens another one.

To open the JPG or PNG itself, run darktablePortable-ThisFile.exe instead. It
never looks for another file.

To open the JPG that belongs to a photo, run darktablePortable-MatchingJPG.exe.
It matches names the same way, but looks for a .jpg or .jpeg file: in the same
folder first, then in the folders directly inside it (such as Exports), then in
the parent folder. If several of the inside folders have one, the first folder
in alphabetical order wins. A JPG given directly is opened as it is. If there
is no JPG, darktable doesn't start and a message says so.

All three use the same settings, and if darktable is already running, they open
the photo there.

To use darktable's own photo library instead, set Library=portable in
darktablePortable.ini.

Only one copy of darktable can run from this folder at a time.

Using darktable from an AI app (MCP, darktable 5.8 or later)
-------------------------------------------------------------
darktable-mcp.cmd starts darktable's MCP server, which lets an AI app such as
Claude or KoboldCpp list darktable's modules, render previews, read edit
histories and apply styles. It keeps its own settings and photo library in
Data\mcp, separate from darktable's, so both can run at the same time. Only
one AI app at a time can use it.

KoboldCpp: start KoboldCpp with --mcpfile pointing at mcp.json in this folder
(or pick mcp.json under "MCP JSON" in its launcher). mcp.json names
darktable-mcp.cmd without a drive letter, so it keeps working when the drive
letter changes. In KoboldAI Lite, open Settings, Tools and switch on
"Enable Toolcalling" and "Include KoboldCpp MCP Bridge", in Instruct mode.
Updating darktable Portable replaces mcp.json. To add other MCP servers, use
a copy kept elsewhere, with the full path to darktable-mcp.cmd in "command".

Claude Desktop: Settings, Developer, Edit Config, and add (with this folder's
path, every backslash doubled), then restart Claude Desktop:

  { "mcpServers": { "darktable": {
      "command": "cmd",
      "args": ["/c", "D:\\darktablePortable\\darktable-mcp.cmd"] } } }

Claude Code:

  claude mcp add darktable -s user -- cmd /c "D:\darktablePortable\darktable-mcp.cmd"

Claude needs the full path, so change it if the drive letter changes.

Options, added after darktable-mcp.cmd (in "args" for Claude Desktop):
  --read-only   the AI can look but not change any photo or the library
  --memory      throwaway library, and no .xmp files written next to photos

Without --memory, edits the AI makes are saved like darktable's own: in the
library in Data\mcp\config and in the .xmp file next to each photo. darktable
must not have the same photo open at the same time.

What is still written outside this folder
-----------------------------------------
  - .xmp sidecar files next to your photos (your edits, see above)
  - Windows' own list of recent folders in file dialogs
  - GPU driver shader caches (NVIDIA, AMD, Intel), kept by the driver itself

darktable
---------
darktable is free software under the GNU General Public License v3.
Source code: https://github.com/darktable-org/darktable
The version included is listed in App\darktable-version.txt.
