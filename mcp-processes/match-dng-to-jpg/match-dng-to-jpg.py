#!/usr/bin/env python3
"""
Match DNG to JPG
================

The launching script: makes Google Pixel DNGs look like the phone's JPGs with darktable. It has three ways to run:

  * a preview (the default), which lists what would happen to each photo and changes nothing;
  * --preview FALSE, with the KoboldCpp agent: it writes KoboldCpp's settings files to the working folder and starts
    KoboldCpp, which starts server.py, the MCP server that does the matching. The AI looks at each match before saving;
  * --preview FALSE --use-ai FALSE: server.py matches and saves the photos on its own.

Requirements
  darktable 5.8 or later, and KoboldCpp to use the AI. Python 3.8+ for this script. The server needs NumPy and Pillow; the packaged
  zip has a Python with both, which is used when it is there.

Usage
  python match-dng-to-jpg.py --photo-folder-path FOLDER --working-folder-path FOLDER [options]
  python match-dng-to-jpg.py --preview FALSE --koboldcpp-file-path FILE --model-file-path FILE --vision-model-file-path FILE
      --darktable-mcp-file-path FILE --photo-folder-path FOLDER --working-folder-path FOLDER [options]

  --help lists every option. No path is built in, guessed or remembered: a run names the ones it still needs.

  Exit codes: 0 done, 1 the task couldn't be done, 2 a mistake on the command line.
"""
from __future__ import annotations

import datetime
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(os.path.dirname(HERE), "common")]
import koboldcpp  # noqa: E402
import selection  # noqa: E402
import sidecar  # noqa: E402
from app_base import (ArgumentParser, DataFileLocked, EXIT_OK, fail, note, number, say,  # noqa: E402
                      setup_working_folder, tolerant_output, warn, yes_no)
from launch import checked_paths, python_for  # noqa: E402

APP_ID = "match-dng-to-jpg"
APP_NAME = "Match DNG to JPG"
APP_VERSION = "1.6.0"         # major.minor.patch: see "Branding and versions" in app-templates' shared/RULES.md
APP_UPDATED = "2026-12-30"    # the date of this version
APP_PAGE_URL = ""             # the app's page on infolific.com (blank: not listed)

# server.py's tools, named here too because this script may run in a Python without the modules the server needs
TOOL_NAMES = ("start_folder", "ask_permission", "next_photo", "adjust_photo", "save_photo", "skip_photo")

PROMPT = """You match Google Pixel DNG photos to the JPGs the phone made, using the MCP tools. darktable does the developing.

Workflow:
1. When the user says start, or anything like it, call start_folder. The user already chose the photo folder, the dates, how many photos, and whether to include subfolders or redo matched photos, when launching. To change any of that they must close this and launch it again, so don't ask for a folder.
2. If it reports photos that need permission, call ask_permission once. The user answers in a window. Never claim permission yourself.
3. Call next_photo. If it says still working, call it again. Matching takes a minute or more per photo.
4. Look at the picture: target JPG on the left, DNG in the middle, difference map on the right. Read the numbers too.
   Negative brightness means the DNG is too dark, positive too bright. An average difference under 3 is close, under 5 is acceptable.
5. The automatic match is usually right, so normally call save_photo at once. Only if you clearly see a remaining difference, call adjust_photo with small steps, at most 3 times.
   Fine sharpness was measured at full size and can't be judged from the picture, so leave the sharpen_, detail_ and denoise settings alone.
6. Call save_photo, then next_photo, and repeat until it says finished. Don't stop to ask between photos.
7. If a warning says the framing doesn't line up and the pictures show different scenes, call skip_photo.
8. At the end, give a short summary: saved, skipped and why.

Never say a photo was saved unless save_photo said so."""


# >>> copied from shared/branding.py block branding
BRAND_NAME = "infolific.com"
BRAND_URL = "https://infolific.com/"
HUB_URL = "https://infolific.com/technology/software-worth-using/ai-created/"


def is_listed() -> bool:
    """Whether the app is listed on infolific.com's page of public apps (HUB_URL), the official record of them: only a
    listed app is branded."""
    return bool(APP_PAGE_URL)


def app_page_url() -> str:
    """The app's page on infolific.com, blank for an app not listed there."""
    return APP_PAGE_URL


def version_text() -> str:
    """The version and its date, as every app shows them: "Version 1.2.0, updated 2026-11-16"."""
    return f"Version {APP_VERSION}, updated {APP_UPDATED}"


def brand_line() -> str:
    """The line that ends --help and the README: the version and its date, then infolific.com and the app's page
    when it is listed there."""
    if not is_listed():
        return f"{version_text()}."
    return f"{version_text()}. {BRAND_NAME}: {APP_PAGE_URL}"


def copyright_text() -> str:
    """The copyright notice, for an executable's properties: "(c) 2026 infolific.com" with the copyright sign."""
    return f"© {APP_UPDATED[:4]} {BRAND_NAME}"


def version_problems(version: str, updated: str, page_url: str) -> list:
    """What is wrong with an app's APP_VERSION, APP_UPDATED and APP_PAGE_URL, as sentences; [] when nothing is. An
    app's tests check its own with this."""
    problems = []
    if not re.fullmatch(r"(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)", version):
        problems.append(f"APP_VERSION {version!r} isn't three whole numbers, such as 1.0.0")
    try:
        dated = bool(re.fullmatch(r"\d{4}-\d{2}-\d{2}", updated)) and bool(datetime.date.fromisoformat(updated))
    except ValueError:   # 2026-02-30
        dated = False
    if not dated:
        problems.append(f"APP_UPDATED {updated!r} isn't a date written YYYY-MM-DD")
    if page_url and not page_url.startswith(BRAND_URL):
        problems.append(f"APP_PAGE_URL {page_url!r} isn't a page on {BRAND_URL}")
    return problems
# <<< copied from shared/branding.py block branding


def make_parser() -> ArgumentParser:
    """The command line: named options, each with a value."""
    parser = ArgumentParser(APP_NAME, description="Make Google Pixel DNGs look like the phone's JPGs with darktable. "
                                                  "Shows a preview unless --preview FALSE is given.",
                            epilog="Exit codes: 0 done, 1 the task couldn't be done, 2 a mistake on the command line.\n"
                                   + brand_line())
    parser.add_argument("--preview", type=yes_no, choices=("TRUE", "FALSE"), default="TRUE",
                        help="TRUE: list what would happen to each photo, and who made the edits it already has. "
                             "Nothing is changed or started\n"
                             "FALSE: edit the photos")
    parser.add_argument("--working-folder-path", metavar="FOLDER",
                        help="needed: the folder for everything written except the edits: the record of edits made, "
                             "backups of replaced XMP files, logs, settings and temporary files. Created if it isn't "
                             "there. Use the same one every time: without its record, earlier matches count as "
                             "manual edits")
    parser.add_argument("--photo-folder-path", metavar="FOLDER",
                        help="needed: the folder with the DNGs and their JPGs. Each edit is saved beside its DNG, as "
                             "<name>.dng.xmp")
    parser.add_argument("--darktable-mcp-file-path", metavar="FILE",
                        help="needed to edit: darktable-mcp.exe, in the App\\darktable\\bin folder of darktable Portable")
    parser.add_argument("--include-subfolders", type=yes_no, choices=("TRUE", "FALSE"), default="FALSE",
                        help="also match the photos in the photo folder's subfolders")
    parser.add_argument("--redo-matched", type=yes_no, choices=("TRUE", "FALSE"), default="FALSE",
                        help="also redo photos matched before, instead of leaving them out")
    parser.add_argument("--replace-existing-edits", type=yes_no, choices=("TRUE", "FALSE"), default="FALSE",
                        help="for photos edited before by hand, or by something that can't be told\n"
                             "TRUE: replace those edits without asking. The old XMP files are backed up first\n"
                             "FALSE: ask in a Yes/No window during the run")
    parser.add_argument("--start-date", metavar="DATE", type=selection.iso_date,
                        help="only photos taken on or after this day, YYYY-MM-DD, by the capture date in the DNG "
                             "(blank: no start)")
    parser.add_argument("--end-date", metavar="DATE", type=selection.iso_date,
                        help="only photos taken on or before this day, YYYY-MM-DD (blank: no end)")
    parser.add_argument("--maximum-photos", metavar="COUNT", type=number(1, 1000000, int),
                        help="edit at most this many photos, in the order of their names (blank: all)")
    parser.add_argument("--light", choices=("as the JPG", "bright", "open shadows", "moody"), default="as the JPG",
                        help="a look to add once the photo matches its JPG. --light, --color and --detail can be mixed\n"
                             "bright: lighter, with the brightest parts protected\n"
                             "open shadows: lifts dark areas and leaves the rest alone\n"
                             "moody: a bit darker, with deeper shadows and calmer color")
    parser.add_argument("--color", choices=("as the JPG", "vivid", "warm", "cool"), default="as the JPG",
                        help="a look to add once the photo matches its JPG\n"
                             "vivid: stronger colors, mostly the weaker ones\n"
                             "warm: a little more yellow\n"
                             "cool: a little more blue")
    parser.add_argument("--detail", choices=("as the JPG", "crisp", "soft"),
                        default="as the JPG",
                        help="a look to add once the photo matches its JPG\n"
                             "crisp: sharper than the JPG, with more local contrast. Brings out noise too\n"
                             "soft: gentler fine detail, for people")
    parser.add_argument("--use-ai", type=yes_no, choices=("TRUE", "FALSE"), default="TRUE",
                        help="TRUE: the AI looks at each match before saving it, and can adjust it\n"
                             "FALSE: save each match as measured, without KoboldCpp or a model. Photos whose framing "
                             "doesn't fit their JPG are skipped")
    parser.add_argument("--use-gpu", type=yes_no, choices=("TRUE", "FALSE"), default="TRUE",
                        help="only without the AI, which needs the graphics card for itself\n"
                             "TRUE: darktable uses the graphics card for large renders, once it has shown that it gives "
                             "the same picture as the CPU\n"
                             "FALSE: the CPU does everything")
    parser.add_argument("--start-koboldcpp", type=yes_no, choices=("TRUE", "FALSE"), default="TRUE",
                        help="with the AI, FALSE: only check the paths and write mcp.json and agent-session.json to "
                             "the working folder")
    parser.add_argument("--koboldcpp-file-path", metavar="FILE", help="needed to use the AI: koboldcpp.exe")
    parser.add_argument("--model-file-path", metavar="FILE",
                        help="needed to use the AI: the language model (.gguf). Its file name becomes part of each edit's name")
    parser.add_argument("--vision-model-file-path", metavar="FILE",
                        help="needed to use the AI: the model's vision part (mmproj-....gguf)")
    parser.add_argument("--context-size", metavar="TOKENS", type=number(32768, 1048576, int), default=40960,
                        help="KoboldCpp's context size. Lower it to 32768, the least the agent needs, if video memory "
                             "runs out")
    parser.add_argument("--port", metavar="PORT", type=number(1, 65535, int), default=5001,
                        help="KoboldCpp's port on this computer")
    return parser


def ai(args) -> bool:
    """Whether the AI looks at the matches; a blank --use-ai is its default."""
    return args.use_ai is not False


def chosen_looks(args) -> list:
    """The looks to add to every match, from the options for them."""
    return [look for look in (args.light, args.color, args.detail) if look and look != "as the JPG"]


def server_command(paths: dict, folder: str, args) -> list:
    """The command that starts server.py. --name=VALUE, so a value can start with a hyphen."""
    model_name = os.path.splitext(os.path.basename(paths["--model-file-path"]))[0] if ai(args) else "Match"
    options = {"--working-folder-path": folder, "--darktable-mcp-file-path": paths["--darktable-mcp-file-path"],
               "--photo-folder-path": paths["--photo-folder-path"],
               "--include-subfolders": "TRUE" if args.include_subfolders else "FALSE",
               "--redo-matched": "TRUE" if args.redo_matched else "FALSE",
               "--replace-existing-edits": "TRUE" if args.replace_existing_edits else "FALSE", "--start-date": args.start_date,
               "--end-date": args.end_date, "--maximum-photos": args.maximum_photos, "--light": args.light,
               "--color": args.color, "--detail": args.detail, "--model-name": model_name,
               "--use-ai": "TRUE" if ai(args) else "FALSE", "--use-gpu": "FALSE" if args.use_gpu is False else "TRUE"}
    # -I ignores PYTHONUTF8 and PYTHONIOENCODING, so without KoboldCpp in between, pass this script's encoding on
    utf8 = "1" if ai(args) or (sys.stdout.encoding or "").lower().replace("-", "") == "utf8" else "0"
    return ([python_for(("numpy", "PIL")), "-I", "-X", f"utf8={utf8}", os.path.join(HERE, "server.py")]
            + [f"{name}={value}" for name, value in options.items()])


NEEDED = {"--working-folder-path": "new folder", "--photo-folder-path": "folder"}
NEEDED_TO_EDIT = {"--darktable-mcp-file-path": "file"}
NEEDED_FOR_AI = {"--koboldcpp-file-path": "file", "--model-file-path": "file", "--vision-model-file-path": "file"}


def select(paths: dict, args) -> selection.Selection:
    """The photos this run is about. Reads the photo folder and the record of earlier edits, and changes nothing."""
    try:
        ledger = sidecar.Ledger(os.path.join(paths["--working-folder-path"], "edited-by-this-tool.json"))
    except DataFileLocked as exc:
        fail(str(exc))
    return selection.Selection(paths["--photo-folder-path"], ledger, bool(args.include_subfolders), bool(args.redo_matched),
                               args.start_date, args.end_date, args.maximum_photos or 0, bool(args.replace_existing_edits))


def show_preview(paths: dict, args, chosen: selection.Selection):
    """Print the selection, and what an editing run would still stop at."""
    say(chosen.listing())
    note("")
    if not os.path.isdir(paths["--working-folder-path"]):
        warn(f"there is no folder at {paths['--working-folder-path']} yet, so earlier matches by this process can't be told "
             "from other edits")
    missing = []
    for option in [*NEEDED_TO_EDIT, *(NEEDED_FOR_AI if ai(args) else ())]:
        path = getattr(args, option[2:].replace("-", "_"))
        if not path:
            missing.append(option)
        elif not os.path.isfile(path):
            warn(f"there is no file at {path} ({option}), which is needed to edit")
    if missing:
        note("To edit, these options are needed too: " + ", ".join(missing))
    note("This was a preview: nothing was changed. To edit the photos, run it again with --preview FALSE.")


def main():
    """Show the preview, or edit the photos with KoboldCpp or without it."""
    tolerant_output()
    parser = make_parser()
    args = parser.parse_args()
    if args.start_date and args.end_date and args.start_date > args.end_date:
        parser.error(f"--start-date {args.start_date} is after --end-date {args.end_date}")
    preview = args.preview is not False
    needed = dict(NEEDED, **({} if preview else NEEDED_TO_EDIT), **(NEEDED_FOR_AI if ai(args) and not preview else {}))
    paths = checked_paths(parser, args, needed)
    chosen = select(paths, args)
    note(f"Photos:         {paths['--photo-folder-path']}")
    note(f"Working folder: {paths['--working-folder-path']}")
    if args.start_date or args.end_date:
        note(f"Taken:          {args.start_date or 'any day'} to {args.end_date or 'any day'}")
    if chosen_looks(args):
        note(f"Look:           {', '.join(chosen_looks(args))}")
    note("")
    if preview:
        show_preview(paths, args, chosen)
        sys.exit(EXIT_OK)
    edited = "Edits to replace" if chosen.replace else "Needing your permission"
    note(f"To edit: {len(chosen.ready)}. {edited}: {len(chosen.permission)}. "
         f"Matched before: {len(chosen.matched)}.")
    if not chosen.ready and not chosen.permission:
        note("There is nothing to edit. Run it with --preview TRUE to see why.")
        sys.exit(EXIT_OK)
    try:
        folder = setup_working_folder(paths["--working-folder-path"])
    except OSError as exc:
        parser.error(f"cannot use {args.working_folder_path} as the working folder ({exc})")
    command = server_command(paths, folder, args)
    if not ai(args):
        sys.exit(subprocess.call(command, cwd=folder))
    try:
        settings = koboldcpp.write_settings(folder, APP_ID, command, PROMPT, TOOL_NAMES)
    except OSError as exc:
        fail(f"cannot write the settings files to {folder} ({exc})")
    if args.start_koboldcpp is False:
        note("The settings files are written. KoboldCpp was not started.")
        sys.exit(EXIT_OK)
    note("Starting KoboldCpp. When the agent is ready, type: Start")
    code = koboldcpp.run(koboldcpp.command(paths["--koboldcpp-file-path"], paths["--model-file-path"],
                                           paths["--vision-model-file-path"], args.context_size, args.port, settings),
                         folder)
    if code:
        fail(f"KoboldCpp ended with exit code {code}")
    sys.exit(EXIT_OK)


if __name__ == "__main__":
    main()
