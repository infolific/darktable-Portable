# MCP processes

Jobs done with darktable's MCP server (`darktable-mcp.exe`, darktable 5.8 or later). Each process has a folder of its own and a launching script that takes every path as a command-line option. The script talks to darktable's server itself.

| Process | Does |
| --- | --- |
| [`match-dng-to-jpg/`](match-dng-to-jpg/README.txt) | Makes Google Pixel DNGs look like the phone's JPGs |

## Layout

| Path | What |
| --- | --- |
| `<process>/<process>.py` | The launching script: options, the preview, and starting the editing |
| `<process>/window.py` | The window (`--gui TRUE`), and the modules only it uses beside it. It starts the same `editor.py` and picks the photos with the same code as the command line. `gui_base.py` holds exact copies of app-templates' window blocks |
| `<process>/editor.py` | The part that edits the photos, run with the packaged Python, and the modules only it uses beside it |
| `<process>/README.txt` | Its user guide |
| `<process>/tests/` | `test_*.py` run with pytest and need no darktable; the other checks need the real one |
| `common/app_base.py` | Command line, console output, working folder and JSON files: exact copies of [app-templates](https://github.com/infolific/app-templates) blocks |
| `common/launch.py` | Checking the paths given, choosing the Python for the editing |
| `common/darktable.py` | Runs `darktable-mcp.exe` on an in-memory library in a temporary folder, on the CPU or the graphics card; `Photo` allows only the modules it is given; `write_edit` has darktable write a sidecar |
| `common/xmp_masks.py` | Adds exposures with drawn masks to a sidecar, which darktable's MCP server can't do |
| `common/report.py` | A process's CSV report for Excel, one file that every run adds to |
| `common/sidecar.py` | XMP sidecars: who made the edits, the record of a process's own edits, a photo's versions, backups, merging |
| `common/permission.py` | The Yes/No window that asks before edits are replaced |
| `tools/build_zip.py` | Builds `mcp-processes.zip`: every process, `common/` and one Python with Tkinter, NumPy, Pillow and rawpy, in this same layout. Needs `zstandard` |
| `tools/make_icon.py` | Draws the window's icon |

## Adding a process

1. Make `<process>/` with a launching script, `editor.py`, `README.txt` and `tests/`, starting from `match-dng-to-jpg/`. The zip picks up every file git tracks, so the build needs no change.
2. Follow app-templates' `shared/RULES.md` and `command-line/RULES.md`. `--gui` comes first, then `--preview` and `--working-folder-path` (app-templates puts the working folder first), so a script launcher shows them at the top. Every input and output path is an option (`-file-path`, `-folder-path`), and no path is built in. Only the window remembers paths, in the working folder. Unlike in app-templates, a blank `--working-folder-path` is a mistake, not the script's folder: a process stops with exit code 2 and names every path that is missing.
   A process that changes photos starts with a preview (`--preview`, TRUE by default) that changes nothing.
3. Keep what only that process does in its folder. Move code to `common/` when a second process needs it.
4. Add it to the table above and its darktable checks to `.github/workflows/mcp-processes.yml`.

## Testing

```
python -m pytest mcp-processes
python <app-templates>/tools/check_copies.py --app-folder-path .
```

The window's tests need Tkinter and a display (`Xvfb` with `openbox` on Linux); `-m "not gui"` leaves them out. The workflow also builds the zip and runs it on Windows with the real darktable, from the command line and from the window, and keeps pictures of the window. Photos of real people or places don't go into the repository: the tests make their own DNGs.
