# MCP processes

Jobs that an AI agent does with darktable's MCP server (`darktable-mcp.exe`, darktable 5.8 or later). Each process has a folder of its own, a launching script that takes every path as a command-line option, and an MCP server that gives the agent only the tools that job needs.

| Process | Does |
| --- | --- |
| [`match-dng-to-jpg/`](match-dng-to-jpg/README.txt) | Makes Google Pixel DNGs look like the phone's JPGs, with or without an AI (KoboldCpp) checking each one |

## Layout

| Path | What |
| --- | --- |
| `<process>/<process>.py` | The launching script: options, the agent's prompt, and starting the agent |
| `<process>/server.py` | The process's MCP server, and the modules only it uses beside it |
| `<process>/README.txt` | Its user guide |
| `<process>/tests/` | `test_*.py` run with pytest and need no darktable; the other checks need the real one |
| `common/app_base.py` | Command line, console output, working folder and JSON files: exact copies of [app-templates](https://github.com/infolific/app-templates) blocks |
| `common/launch.py` | Checking the paths given, choosing the Python for the server |
| `common/koboldcpp.py` | KoboldCpp's settings files and command line |
| `common/darktable.py` | Runs `darktable-mcp.exe` on an in-memory library in a temporary folder, on the CPU or the graphics card; `Photo` allows only the modules it is given; `write_edit` has darktable write a sidecar |
| `common/xmp_masks.py` | Adds exposures with drawn masks to a sidecar, which darktable's MCP server can't do |
| `common/report.py` | A process's CSV report for Excel, one file that every run adds to |
| `common/sidecar.py` | XMP sidecars: who made the edits, the record of a process's own edits, backups, merging |
| `common/mcp_stdio.py`, `common/permission.py` | The MCP protocol; the Yes/No window only a person can answer |
| `tools/build_zip.py` | Builds `mcp-processes.zip`: every process, `common/` and one Python with NumPy, Pillow and rawpy, in this same layout |

## Adding a process

1. Make `<process>/` with a launching script, `server.py`, `README.txt` and `tests/`, starting from `match-dng-to-jpg/`. The zip picks up every file git tracks, so the build needs no change.
2. Follow app-templates' `shared/RULES.md` and `command-line/RULES.md`. `--preview` comes first and `--working-folder-path` second (app-templates puts the working folder first), so a script launcher shows them at the top. Every input and output path is an option (`-file-path`, `-folder-path`), and no path is built in or remembered. Unlike in app-templates, a blank `--working-folder-path` is a mistake, not the script's folder: a process stops with exit code 2 and names every path that is missing.
   A process that changes photos starts with a preview (`--preview`, TRUE by default) that changes nothing.
3. Keep what only that process does in its folder. Move code to `common/` when a second process needs it.
4. Add it to the table above and its darktable checks to `.github/workflows/mcp-processes.yml`.

## Testing

```
python -m pytest mcp-processes
python <app-templates>/tools/check_copies.py --app-folder-path .
```

The workflow also builds the zip and runs it on Windows with the real darktable. Photos of real people or places don't go into the repository: the tests make their own DNGs.
