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
Double-click AddToOpenWith.cmd. darktable Portable then shows up when you
right-click a photo (RAW, JPG, PNG or TIFF) and choose "Open with". It doesn't
become the default app for anything, and it only writes to your own user
settings (no administrator rights needed). Run it again if you move this
folder or the drive gets a different letter. RemoveFromOpenWith.cmd takes it
out again; run that before deleting this folder.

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

To use darktable's own photo library instead, set Library=portable in
darktablePortable.ini.

Only one copy of darktable can run from this folder at a time.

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
