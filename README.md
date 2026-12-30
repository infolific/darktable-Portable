# darktable Portable

A portable build of [darktable](https://www.darktable.org/) for Windows 10 and later (64-bit). Everything darktable keeps between sessions stays in the app's own folder, so it can run from a USB drive or any folder without installing.

This repository holds no darktable code. It packages the official darktable Windows release with a small launcher, `darktablePortable.exe`, and a few helper scripts.

## Download

Each push builds `darktablePortable-<darktable version>.zip` on the [Actions page](../../actions). Pushing a `v*` tag also publishes it on the [Releases page](../../releases). Unzip it anywhere and start `darktablePortable.exe`. `README.txt` inside the zip is the user guide.

## What the launcher does

- Starts the bundled darktable with `--configdir Data\config`, `--cachedir Data\cache` and `--tmpdir Data\tmp`, and points `HOME`, `XDG_*`, `TMP` and `TEMP` into `Data\`. That also catches the files darktable and its libraries write outside those folders (log file, AI models, G'MIC LUT cache, Lensfun updates, GTK's recent-files list). `GSETTINGS_BACKEND=memory` keeps GTK's file dialog out of the registry.
- **Editor-only mode** (default): `--library :memory:`, so no photo paths are stored and photos can be on any drive. Edits are kept in `.xmp` sidecars next to each photo, and sidecar writing is forced on. `Library=portable` in `darktablePortable.ini` keeps a library instead.
- **RAW lookup**: given a JPG, PNG or other non-RAW file (say from a photo manager), it opens the RAW file with the same name, from the same folder or the one above, falling back to the part of the name before the first dot (Pixel phones save `PXL_….RAW-01.COVER.jpg` next to `PXL_….RAW-02.ORIGINAL.dng`), matching names regardless of case (Cryptomator vaults are case-sensitive). With no RAW, it shows a popup and opens nothing. The extensions and an on/off switch are in the `.ini`.
- **Opening the JPG itself**: `darktablePortable-ThisFile.exe` is the same launcher without the RAW lookup. It opens exactly the file it is given and shares the settings, the `Data` folder and the running darktable with `darktablePortable.exe`.
- **Opening the matching JPG**: `darktablePortable-MatchingJPG.exe` does the reverse of the RAW lookup. Given a RAW (or any non-JPG file), it opens the `.jpg` or `.jpeg` with the same name, from the same folder, a folder directly inside it (such as `Exports`) or the one above.
- **One darktable at a time**: a second launch hands its photos to the running darktable. It writes them to `Data\tmp\open-requests.txt`, where `darktable_portable.lua` (loaded with `--luacmd`) picks them up and opens them in the darkroom.
- Makes `darktablePortable.ini` from `App\darktablePortable.default.ini` on first run and never replaces it, so a new zip unpacked over an old one can't overwrite settings. The zip has no `Data` folder and no `darktablePortable.ini`.
- Empties `Data\tmp` before and after each run and clears stale database locks carried over from another PC.

## Helper scripts in the zip

| Script | Does |
| --- | --- |
| `Update.cmd` | Drag a newer zip onto it: backs up settings to `Backups\<date>`, swaps the `App` folder, never touches `Data` or `darktablePortable.ini`, rolls back on failure. |
| `ImportSettings.cmd` | Searches up to two folders for another darktable's settings, then copies the one you pick into `Data\config` (not its photo library). Backs up the current settings first. |
| `AddToOpenWith.cmd` / `RemoveFromOpenWith.cmd` | Lists the three launchers under Explorer's "Open with" for RAW, JPG, PNG and TIFF files: "darktable Portable" (opens the matching RAW), "darktable Portable (this file)" and "darktable Portable (matching JPG)". Current user only, never the default app. |
| `darktable-mcp.cmd` / `mcp.json` | Starts darktable's MCP server (darktable 5.8 or later) for Claude, KoboldCpp or another MCP client, with its own settings and library in `Data\mcp` and the same HOME, XDG and TEMP redirections as the launcher. `mcp.json` names it without a drive letter, for KoboldCpp's `--mcpfile`. Options: `--read-only`, `--memory`. |

## Using darktable from an AI app (MCP)

darktable 5.8 and later ship `darktable-mcp.exe`, an [MCP](https://modelcontextprotocol.io) server that lets an AI app list darktable's modules, render previews, read edit histories and apply styles. Start it through `darktable-mcp.cmd` in the package folder, not directly: the wrapper keeps the server's settings, library and cache in `Data\mcp`, and sets the same `HOME`, `XDG_*` and `TEMP` redirections as the launcher. Because `Data\mcp` is separate from `Data\config`, darktable and the AI app can run at the same time. Only one AI app at a time can use the server.

The examples assume the package is at `D:\darktablePortable`.

**KoboldCpp.** Start KoboldCpp with the bundled `mcp.json`, or pick that file under "MCP JSON" in KoboldCpp's launcher:

```
koboldcpp.exe --model your-model.gguf --mcpfile D:\darktablePortable\mcp.json
```

`mcp.json` names `darktable-mcp.cmd` without a drive letter, and KoboldCpp starts it from the folder that holds `mcp.json`, so this keeps working when the drive letter changes. In KoboldAI Lite, open Settings > Tools, switch on "Enable Toolcalling" and "Include KoboldCpp MCP Bridge", and use Instruct mode. Updating the package replaces `mcp.json`; to add other MCP servers, keep a copy elsewhere with the full path to `darktable-mcp.cmd` in `command`. The `render` tool returns a PNG preview, which only helps a model with vision; `image_stats` returns numbers that any model can use.

**Claude Desktop.** Open Settings > Developer > Edit Config, add the server, and restart Claude Desktop. Claude Desktop can't start a `.cmd` file directly, so run it through `cmd /c`:

```json
{
  "mcpServers": {
    "darktable": {
      "command": "cmd",
      "args": ["/c", "D:\\darktablePortable\\darktable-mcp.cmd"]
    }
  }
}
```

**Claude Code.**

```
claude mcp add darktable -s user -- cmd /c "D:\darktablePortable\darktable-mcp.cmd"
```

Check it with `claude mcp list`, or `/mcp` in a session. Claude needs the full path, so update it if the drive letter changes.

**Options.** Add these after `darktable-mcp.cmd` (in `args` for Claude Desktop, at the end of the command for Claude Code):

| Option | Does |
| --- | --- |
| `--read-only` | The AI can look but can't change any photo or the library. |
| `--memory` | Throwaway library, and no `.xmp` files written next to photos. |
| anything else | Passed on to darktable, for example `--library "D:\darktablePortable\Data\config\library.db"` to work on the launcher's library (`Library=portable`) while darktable is closed. |

Without `--memory`, edits the AI makes are saved the way darktable saves its own: in the library in `Data\mcp\config` and in the `.xmp` file next to each photo. Don't have the same photo open in darktable at the same time.

### Ready-made MCP processes

[`mcp-processes/`](mcp-processes/README.md) holds jobs that an AI agent does with `darktable-mcp.exe`, each with its own launching script that takes every path as an option. The first, [`match-dng-to-jpg`](mcp-processes/match-dng-to-jpg/README.txt), makes Google Pixel DNGs look like the phone's JPGs, driven by KoboldCpp. They are a separate download from the darktable Portable zip: `mcp-processes.zip`, built by the "MCP processes" workflow on the [Actions page](../../actions).

## Repository layout

| Path | What |
| --- | --- |
| `launcher/` | `darktablePortable.c`, its resources, `darktablePortable.default.ini`, and `build-msvc.cmd` |
| `packaging/` | Files copied into the zip: `README.txt`, the helper scripts, `darktable_portable.lua` |
| `mcp-processes/` | Jobs for an AI agent using darktable's MCP server; its [README](mcp-processes/README.md) has the layout and how to add one |
| `scripts/package.ps1` | Downloads the official installer, checks its SHA-256 against GitHub's record, installs it silently into the package and zips it |
| `scripts/*-tests.ps1`, `smoke-test.ps1` | Tests run by CI; the smoke test starts darktable and checks nothing is written outside the folder |
| `.github/workflows/build.yml` | Builds, tests, packages and smoke-tests on Windows; publishes a release for `v*` tags |
| `.github/workflows/mcp-processes.yml` | Tests the MCP processes with the real darktable on Windows and builds `mcp-processes.zip` |

## Building locally

On Windows with Visual Studio or its Build Tools (C++ workload):

1. `launcher\build-msvc.cmd`
2. `pwsh scripts\launcher-tests.ps1 -Launcher launcher\darktablePortable.exe`
3. `pwsh scripts\package.ps1 -Version 5.6.2`. This runs the official installer silently into `build\`, so use a throwaway machine or VM.

To pick a darktable version in CI, run the workflow manually with `darktable_version`; otherwise it uses the latest release.

## Licence

darktable is free software under the GNU General Public License v3; its source is at <https://github.com/darktable-org/darktable>. The darktable icon in `launcher\darktable.ico` comes from the darktable project.
