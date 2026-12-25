# darktable Portable

A portable build of [darktable](https://www.darktable.org/) for Windows 10 and later (64-bit). Everything darktable keeps between sessions stays in the app's own folder, so it can run from a USB drive or any folder without installing.

This repository holds no darktable code. It packages the official darktable Windows release with a small launcher, `darktablePortable.exe`, and a few helper scripts.

## Download

Each push builds `darktablePortable-<darktable version>.zip` on the [Actions page](../../actions). Pushing a `v*` tag also publishes it on the [Releases page](../../releases). Unzip it anywhere and start `darktablePortable.exe`. `README.txt` inside the zip is the user guide.

## What the launcher does

- Starts the bundled darktable with `--configdir Data\config`, `--cachedir Data\cache` and `--tmpdir Data\tmp`, and points `HOME`, `XDG_*`, `TMP` and `TEMP` into `Data\`. That also catches the files darktable and its libraries write outside those folders (log file, AI models, G'MIC LUT cache, Lensfun updates, GTK's recent-files list). `GSETTINGS_BACKEND=memory` keeps GTK's file dialog out of the registry.
- **Editor-only mode** (default): `--library :memory:`, so no photo paths are stored and photos can be on any drive. Edits are kept in `.xmp` sidecars next to each photo, and sidecar writing is forced on. `Library=portable` in `darktablePortable.ini` keeps a library instead.
- **RAW lookup**: given a JPG, PNG or other non-RAW file (say from a photo manager), it opens the RAW file with the same name, from the same folder or the one above, falling back to the part of the name before the first dot (Pixel phones save `PXL_….RAW-01.COVER.jpg` next to `PXL_….RAW-02.ORIGINAL.dng`), matching names regardless of case (Cryptomator vaults are case-sensitive). With no RAW, it shows a popup and opens nothing. The extensions and an on/off switch are in the `.ini`.
- **One darktable at a time**: a second launch hands its photos to the running darktable. It writes them to `Data\tmp\open-requests.txt`, where `darktable_portable.lua` (loaded with `--luacmd`) picks them up and opens them in the darkroom.
- Makes `darktablePortable.ini` from `App\darktablePortable.default.ini` on first run and never replaces it, so a new zip unpacked over an old one can't overwrite settings. The zip has no `Data` folder and no `darktablePortable.ini`.
- Empties `Data\tmp` before and after each run and clears stale database locks carried over from another PC.

## Helper scripts in the zip

| Script | Does |
| --- | --- |
| `Update.cmd` | Drag a newer zip onto it: backs up settings to `Backups\<date>`, swaps the `App` folder, never touches `Data` or `darktablePortable.ini`, rolls back on failure. |
| `ImportSettings.cmd` | Searches up to two folders for another darktable's settings, then copies the one you pick into `Data\config` (not its photo library). Backs up the current settings first. |
| `AddToOpenWith.cmd` / `RemoveFromOpenWith.cmd` | Lists the launcher under Explorer's "Open with" for RAW, JPG, PNG and TIFF files. Current user only, never the default app. |
| `darktable-mcp.cmd` / `mcp.json` | Starts darktable's MCP server (darktable 5.8 or later) for Claude, KoboldCpp or another MCP client, with its own settings and library in `Data\mcp` and the same HOME, XDG and TEMP redirections as the launcher. `mcp.json` names it without a drive letter, for KoboldCpp's `--mcpfile`. Options: `--read-only`, `--memory`. |

## Repository layout

| Path | What |
| --- | --- |
| `launcher/` | `darktablePortable.c`, its resources, `darktablePortable.default.ini`, and `build-msvc.cmd` |
| `packaging/` | Files copied into the zip: `README.txt`, the helper scripts, `darktable_portable.lua` |
| `scripts/package.ps1` | Downloads the official installer, checks its SHA-256 against GitHub's record, installs it silently into the package and zips it |
| `scripts/*-tests.ps1`, `smoke-test.ps1` | Tests run by CI; the smoke test starts darktable and checks nothing is written outside the folder |
| `.github/workflows/build.yml` | Builds, tests, packages and smoke-tests on Windows; publishes a release for `v*` tags |

## Building locally

On Windows with Visual Studio or its Build Tools (C++ workload):

1. `launcher\build-msvc.cmd`
2. `pwsh scripts\launcher-tests.ps1 -Launcher launcher\darktablePortable.exe`
3. `pwsh scripts\package.ps1 -Version 5.6.2`. This runs the official installer silently into `build\`, so use a throwaway machine or VM.

To pick a darktable version in CI, run the workflow manually with `darktable_version`; otherwise it uses the latest release.

## Licence

darktable is free software under the GNU General Public License v3; its source is at <https://github.com/darktable-org/darktable>. The darktable icon in `launcher\darktable.ico` comes from the darktable project.
