#!/usr/bin/env python3
"""
Match DNG to JPG
================

The launching script: makes Google Pixel DNGs look like the phone's JPGs with darktable, driven by the KoboldCpp
agent. It checks the paths it is given, writes KoboldCpp's settings files to the working folder and starts KoboldCpp,
which starts server.py, the MCP server that does the matching.

Requirements
  darktable 5.8 or later and KoboldCpp. Python 3.8+ for this script. The server needs NumPy and Pillow; the packaged
  zip has a Python with both, which is used when it is there.

Usage
  python match_dng_to_jpg.py --koboldcpp-file-path FILE --model-file-path FILE --vision-model-file-path FILE
      --darktable-mcp-file-path FILE --photo-folder-path FOLDER --working-folder-path FOLDER [options]
  match-dng-to-jpg.cmd takes the same options and runs this script with the package's own Python.

  --help lists every option. No path is built in or remembered.

  Exit codes: 0 done, 1 the task couldn't be done, 2 a mistake on the command line.
"""
from __future__ import annotations

import datetime
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "common"))
import koboldcpp  # noqa: E402
from app_base import (ArgumentParser, EXIT_OK, default_working_folder, fail, note, number,  # noqa: E402
                      setup_working_folder, tolerant_output, yes_no)
from launch import check_quotes, checked_paths, python_for  # noqa: E402

APP_ID = "match-dng-to-jpg"
APP_NAME = "Match DNG to JPG"
APP_VERSION = "1.0.0"         # major.minor.patch: see "Branding and versions" in app-templates' shared/RULES.md
APP_UPDATED = "2026-12-30"    # the date of this version
APP_PAGE_URL = ""             # the app's page on infolific.com (blank: not listed)

# server.py's tools, named here too because this script may run in a Python without the modules the server needs
TOOL_NAMES = ("start_folder", "ask_permission", "next_photo", "adjust_photo", "save_photo", "skip_photo")

PROMPT = """You match Google Pixel DNG photos to the JPGs the phone made, using the MCP tools. darktable does the developing.

Workflow:
1. When the user says start, or anything like it, call start_folder. The user already chose the photo folder, and whether to include subfolders or redo matched photos, when launching. To change any of that they must close this and launch it again, so don't ask for a folder.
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
    parser = ArgumentParser(APP_NAME, description="Make Google Pixel DNGs look like the phone's JPGs, using darktable "
                                                  "driven by the KoboldCpp agent.",
                            epilog="Exit codes: 0 done, 1 the task couldn't be done, 2 a mistake on the command line.\n"
                                   + brand_line())
    parser.add_argument("--working-folder-path", metavar="FOLDER",
                        help="everything written except the edits: the record of edits made, backups of replaced XMP "
                             "files, logs, settings and temporary files, created if needed. Use the same folder every "
                             "time: without its record, earlier matches count as manual edits "
                             f"(blank: {default_working_folder()})".replace("%", "%%"))
    parser.add_argument("--photo-folder-path", metavar="FOLDER",
                        help="needed: the folder with the DNGs and their JPGs. Each edit is saved beside its DNG, as "
                             "<name>.dng.xmp")
    parser.add_argument("--include-subfolders", type=yes_no, choices=("TRUE", "FALSE"), default="FALSE",
                        help="also match the photos in the photo folder's subfolders")
    parser.add_argument("--redo-matched", type=yes_no, choices=("TRUE", "FALSE"), default="FALSE",
                        help="also redo photos matched before, instead of leaving them out")
    parser.add_argument("--darktable-mcp-file-path", metavar="FILE",
                        help="needed: darktable-mcp.exe, in the App\\darktable\\bin folder of darktable Portable")
    parser.add_argument("--koboldcpp-file-path", metavar="FILE", help="needed: koboldcpp.exe")
    parser.add_argument("--model-file-path", metavar="FILE",
                        help="needed: the language model (.gguf). Its file name becomes part of each edit's name")
    parser.add_argument("--vision-model-file-path", metavar="FILE",
                        help="needed: the model's vision part (mmproj-....gguf)")
    parser.add_argument("--context-size", metavar="TOKENS", type=number(32768, 1048576, int), default=40960,
                        help="KoboldCpp's context size. Lower it to 32768, the least the agent needs, if video memory "
                             "runs out")
    parser.add_argument("--port", metavar="PORT", type=number(1, 65535, int), default=5001,
                        help="KoboldCpp's port on this computer")
    parser.add_argument("--start-koboldcpp", type=yes_no, choices=("TRUE", "FALSE"), default="TRUE",
                        help="FALSE: only check the paths and write mcp.json and agent-session.json to the working "
                             "folder")
    return parser


def server_command(paths: dict, folder: str, args) -> list:
    """The command that starts server.py, for mcp.json. --name=VALUE, so a value can start with a hyphen."""
    model_name = os.path.splitext(os.path.basename(paths["--model-file-path"]))[0]
    options = {"--working-folder-path": folder, "--darktable-mcp-file-path": paths["--darktable-mcp-file-path"],
               "--photo-folder-path": paths["--photo-folder-path"],
               "--include-subfolders": "TRUE" if args.include_subfolders else "FALSE",
               "--redo-matched": "TRUE" if args.redo_matched else "FALSE", "--model-name": model_name}
    return ([python_for(("numpy", "PIL")), "-I", "-X", "utf8", os.path.join(HERE, "server.py")]
            + [f"{name}={value}" for name, value in options.items()])


def main():
    """Check the paths, write KoboldCpp's settings files and run KoboldCpp until it is closed."""
    tolerant_output()
    parser = make_parser()
    args = parser.parse_args()
    check_quotes(parser, "--working-folder-path", args.working_folder_path)
    paths = checked_paths(parser, args, {
        "--photo-folder-path": "folder", "--darktable-mcp-file-path": "file", "--koboldcpp-file-path": "file",
        "--model-file-path": "file", "--vision-model-file-path": "file"})
    try:
        folder = setup_working_folder(args.working_folder_path or default_working_folder())
    except OSError as exc:
        if args.working_folder_path:
            parser.error(f"cannot use {args.working_folder_path} as the working folder ({exc})")
        fail(f"cannot write to {default_working_folder()} ({exc}). Choose a folder with --working-folder-path")
    try:
        settings = koboldcpp.write_settings(folder, APP_ID, server_command(paths, folder, args), PROMPT, TOOL_NAMES)
    except OSError as exc:
        fail(f"cannot write the settings files to {folder} ({exc})")
    note(f"Photos:         {paths['--photo-folder-path']}")
    note(f"Working folder: {folder}")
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
