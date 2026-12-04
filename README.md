# darktable Portable

A portable build of [darktable](https://www.darktable.org/) for Windows 10 and later (64-bit). Everything darktable keeps between sessions stays in the app's own folder, so it can run from a USB drive or any folder without installing.

This repository holds no darktable code. It packages the official darktable Windows release with a small launcher, `DarktablePortable.exe`.

## How it works

The launcher starts the bundled `darktable.exe` with:

- `--configdir Data\config`, `--cachedir Data\cache`, `--tmpdir Data\tmp`
- `HOME`, `XDG_CONFIG_HOME`, `XDG_CACHE_HOME`, `XDG_DATA_HOME`, `TMP` and `TEMP` pointed into `Data\`, which catches the files darktable and its libraries write outside those three folders (log file, AI models, G'MIC LUT cache, Lensfun updates, GTK's recent-files list)
- `GSETTINGS_BACKEND=memory`, so GTK's file dialog doesn't store state in the registry
- `--library :memory:` by default (editor-only mode, below)

It also empties `Data\tmp` before and after each run, clears stale database lock files carried over from another PC, and allows one running copy per portable folder.

### Editor-only mode

darktable Portable is set up as an image editor alongside another photo manager. darktable's photo library is kept in memory and discarded when it closes, so no photo paths are stored and photos can be on any drive. Edits are saved in `.xmp` sidecars next to each photo and read back the next time it's opened. Set `Library=portable` in `DarktablePortable.ini` to keep a persistent library instead.

## Folder layout

```
DarktablePortable\
  DarktablePortable.exe     launcher
  DarktablePortable.ini     settings
  README.txt
  App\darktable\            unmodified official darktable install
  Data\                     created on first run: config, cache, home, xdg, tmp
```

## Building

The GitHub Actions workflow builds a zip on every push and attaches it to a GitHub release when a `v*` tag is pushed. To pick a darktable version, run the workflow manually with `darktable_version`.

Locally:

1. Build the launcher with MinGW-w64: `make -C launcher` (Linux: `apt install gcc-mingw-w64-x86-64`).
2. On Windows, run `pwsh scripts\package.ps1 -Version 5.6.0`. It runs the official installer silently into `build\`, so use a throwaway machine or VM.
3. Optionally check the result: `pwsh scripts\smoke-test.ps1 -Package build\DarktablePortable`.

## Licence

darktable is free software under the GNU General Public License v3; its source is at <https://github.com/darktable-org/darktable>. The darktable icon in `launcher\darktable.ico` comes from the darktable project.
