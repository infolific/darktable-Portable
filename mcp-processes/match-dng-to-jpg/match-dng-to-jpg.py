#!/usr/bin/env python3
"""
Match DNG to JPG
================

The launching script: makes Google Pixel DNGs look like the phone's JPGs with darktable. It has three ways to run:

  * --gui TRUE, which opens a window with every option, the photos and the report (window.py);
  * a preview (the default), which lists what would happen to each photo and changes nothing;
  * --preview FALSE, which starts editor.py to match the photos and save the edits.

With --clean-up-looks TRUE it doesn't match: it keeps the version picked for each photo that --compare-looks made several
versions of. That works on the XMP files alone, without darktable.

Requirements
  darktable 5.8 or later. Python 3.8+ for this script. The editing needs NumPy and Pillow, and the window Tkinter and
  Pillow; the packaged zip has a Python with all of them, which is used when it is there.

Usage
  python match-dng-to-jpg.py --gui TRUE [options]
  python match-dng-to-jpg.py --photo-folder-path FOLDER --working-folder-path FOLDER [options]
  python match-dng-to-jpg.py --preview FALSE --photo-folder-path FOLDER --working-folder-path FOLDER
      --darktable-mcp-file-path FILE [options]

  --help lists every option. No path is built in, guessed or remembered: a run names the ones it still needs.
  Only the window remembers what was chosen in it, in the working folder.

  Exit codes: 0 done, 1 the task couldn't be done, 2 a mistake on the command line.
"""
from __future__ import annotations

import datetime
import os
import re
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(os.path.dirname(HERE), "common")]
import compare  # noqa: E402
import estimate  # noqa: E402
import selection  # noqa: E402
import sidecar  # noqa: E402
from app_base import (ArgumentParser, DataFileLocked, EXIT_FAILED, EXIT_OK, fail, note, number, say,  # noqa: E402
                      setup_working_folder, tolerant_output, warn, yes_no)
from launch import NoPython, check_quotes, checked_paths, python_for, window_python  # noqa: E402
from report import Report  # noqa: E402

APP_ID = "match-dng-to-jpg"
APP_NAME = "Match DNG to JPG"
APP_VERSION = "2.4.0"         # major.minor.patch: see "Branding and versions" in app-templates' shared/RULES.md
APP_UPDATED = "2026-12-31"    # the date of this version
APP_PAGE_URL = ""             # the app's page on infolific.com (blank: not listed)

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
    parser.add_argument("--gui", type=yes_no, choices=("TRUE", "FALSE"), default="FALSE",
                        help="TRUE: open a window to choose the photos and options, start the matching and read the report. The "
                             "other options fill it in, and those left at their defaults are as they were in it last time. "
                             "--preview doesn't count: nothing is changed until you click Start\n"
                             "FALSE: run without a window")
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
    parser.add_argument("--dng-file-paths", metavar="FILES", type=selection.dng_list,
                        help="match only these DNGs, with commas between them: \"PXL_1.dng, PXL_2.dng\". Each is a name in the photo "
                             "folder or a full path; when all are full paths, --photo-folder-path isn't needed. The list overrides "
                             "every other choice of photos: the dates, --maximum-photos, --include-subfolders, and leaving out "
                             "photos matched before (blank: the photos in the photo folder)")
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
    parser.add_argument("--compare-looks", metavar="LOOKS", type=compare.looks_list,
                        help="make several versions of each photo to choose from: the plain match, and one for each look in "
                             "this list. Commas separate the versions, and + mixes looks in one: \"moody, vivid + crisp\". "
                             "darktable shows them in the duplicate manager. --light, --color and --detail are ignored "
                             "(blank: one version)")
    parser.add_argument("--clean-up-looks", type=yes_no, choices=("TRUE", "FALSE"), default="FALSE",
                        help="TRUE: don't match, but keep one version of each photo made with --compare-looks: the one with the "
                             "word keep in its name in darktable, or the only one left. The others are backed up and removed. "
                             "Options for matching are ignored\n"
                             "FALSE: match photos")
    parser.add_argument("--use-gpu", type=yes_no, choices=("TRUE", "FALSE"), default="TRUE",
                        help="TRUE: darktable uses the graphics card for large renders, once it has shown that it gives "
                             "the same picture as the CPU\n"
                             "FALSE: the CPU does everything")
    return parser


EDITOR_NEEDS = ("numpy", "PIL")     # the modules editor.py needs


def chosen_looks(args) -> list:
    """The looks to add to every match, from the options for them."""
    return [look for look in (args.light, args.color, args.detail) if look and look != "as the JPG"]


def editor_command(paths: dict, folder: str, args, python: str = "", **more) -> list:
    """The command that starts editor.py, with python, or the one there is for it. more holds options that only editor.py has.
    --name=VALUE, so a value can start with a hyphen."""
    options = {"--working-folder-path": folder, "--darktable-mcp-file-path": paths["--darktable-mcp-file-path"],
               "--photo-folder-path": paths.get("--photo-folder-path", ""), "--dng-file-paths": args.dng_file_paths,
               "--include-subfolders": "TRUE" if args.include_subfolders else "FALSE",
               "--redo-matched": "TRUE" if args.redo_matched else "FALSE",
               "--replace-existing-edits": "TRUE" if args.replace_existing_edits else "FALSE", "--start-date": args.start_date,
               "--end-date": args.end_date, "--maximum-photos": args.maximum_photos, "--light": args.light,
               "--color": args.color, "--detail": args.detail, "--compare-looks": args.compare_looks,
               "--use-gpu": "FALSE" if args.use_gpu is False else "TRUE",
               **{"--" + name.replace("_", "-"): value for name, value in more.items()}}
    # -I ignores PYTHONUTF8 and PYTHONIOENCODING, so pass this script's encoding on. The window, which gives python, reads UTF-8
    utf8 = "1" if python or (sys.stdout.encoding or "").lower().replace("-", "") == "utf8" else "0"
    return ([python or python_for(EDITOR_NEEDS), "-I", "-X", f"utf8={utf8}", os.path.join(HERE, "editor.py")]
            + [f"{name}={value}" for name, value in options.items()])


NEEDED = {"--working-folder-path": "new folder", "--photo-folder-path": "folder"}
NEEDED_TO_EDIT = {"--darktable-mcp-file-path": "file"}


def needs_photo_folder(args) -> bool:
    """Whether the photos can't be found without --photo-folder-path: not when a list has all their full paths."""
    return not args.dng_file_paths or not all(os.path.isabs(entry) for entry in selection.split_list(args.dng_file_paths))


def needed_paths(args, *more) -> dict:
    """The options that this run can't do without, for checked_paths."""
    needed = {option: kind for group in (NEEDED, *more) for option, kind in group.items()}
    if not needs_photo_folder(args):
        del needed["--photo-folder-path"]
    return needed


def read_ledger(paths: dict) -> sidecar.Ledger:
    """The record of the edits this process made."""
    try:
        return sidecar.Ledger(os.path.join(paths["--working-folder-path"], "edited-by-this-tool.json"))
    except DataFileLocked as exc:
        fail(str(exc))


def select(paths: dict, args) -> selection.Selection:
    """The photos this run is about. Reads the photo folder and the record of earlier edits, and changes nothing."""
    ledger = read_ledger(paths)
    return selection.Selection(paths.get("--photo-folder-path", ""), ledger, bool(args.include_subfolders), bool(args.redo_matched),
                               args.start_date, args.end_date, args.maximum_photos or 0, bool(args.replace_existing_edits),
                               args.dng_file_paths)


def time_estimate(working_folder: str, args, photos: list, warn=warn) -> estimate.Estimate:
    """How long matching these photos will take, by the report in the working folder."""
    report = Report(estimate.report_path(working_folder, APP_NAME), (), (estimate.RUN, estimate.FOLDER, estimate.PHOTO), warn)
    past = estimate.history(report.read())
    versions = len(compare.parse(args.compare_looks)) if args.compare_looks else 0
    return estimate.Estimate(past, photos, versions, estimate.expects_card(past, args.use_gpu is not False))


def tell_time(paths: dict, args, chosen: selection.Selection):
    """Print how long matching the selection will take."""
    asked = [] if chosen.replace else [dng for dng, *_ in chosen.permission]
    photos = [dng for dng, *_ in chosen.ready + chosen.permission]
    if not photos:
        return
    guess = time_estimate(paths["--working-folder-path"], args, photos)
    say("\n" + guess.text())
    if asked:
        say(f"That includes {estimate.duration(guess.seconds(asked))} for {estimate.count(len(asked))} edited only if you say Yes")


def show_preview(paths: dict, args, chosen: selection.Selection):
    """Print the selection, and what an editing run would still stop at."""
    say(chosen.listing())
    tell_time(paths, args, chosen)
    note("")
    if not os.path.isdir(paths["--working-folder-path"]):
        warn(f"there is no folder at {paths['--working-folder-path']} yet, so earlier matches by this process can't be told "
             "from other edits")
    missing = []
    for option in NEEDED_TO_EDIT:
        path = getattr(args, option[2:].replace("-", "_"))
        if not path:
            missing.append(option)
        elif not os.path.isfile(path):
            warn(f"there is no file at {path} ({option}), which is needed to edit")
    if missing:
        note("To edit, these options are needed too: " + ", ".join(missing))
    note("This was a preview: nothing was changed. To edit the photos, run it again with --preview FALSE.")


def darktable_is_open() -> bool:
    """Whether darktable's window is open. False when Windows can't say."""
    try:
        found = subprocess.run(["tasklist", "/FI", "IMAGENAME eq darktable.exe", "/FO", "CSV", "/NH"], stdin=subprocess.DEVNULL,
                               stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=30,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
    except (OSError, subprocess.SubprocessError):
        return False
    return b'"darktable.exe"' in found.lower()


CLOSE_DARKTABLE = "close darktable first. It would write the versions it has open back to the folder. Nothing was changed"


def plan_clean_up(paths: dict, args, ledger: sidecar.Ledger) -> compare.CleanUp:
    """What the cleanup would do to the photos that the options choose."""
    return compare.CleanUp(paths.get("--photo-folder-path", ""), ledger, bool(args.include_subfolders), args.start_date,
                           args.end_date, args.maximum_photos or 0, args.dng_file_paths)


def run_clean_up(working_folder: str, chosen: compare.CleanUp, show) -> int:
    """Do what the cleanup planned, with a line for show(text) and the log about each photo. Returns how many failed."""
    with open(os.path.join(working_folder, "log.txt"), "a", encoding="utf-8") as log:
        def tell(text):
            show(text)
            log.write(time.strftime("%Y-%m-%d %H:%M:%S ") + "clean up: " + text + "\n")
        return chosen.run(os.path.join(working_folder, "xmp-backups"), tell)


def clean_up(paths: dict, args, preview: bool):
    """Keep the picked version of each photo and remove the others, or list what that would do. Exits."""
    if not os.path.isdir(paths["--working-folder-path"]):
        fail(f"there is no folder at {paths['--working-folder-path']} (--working-folder-path). Use the one the versions were made "
             "with: its record tells which versions are this process's own")
    chosen = plan_clean_up(paths, args, read_ledger(paths))
    if preview:
        say(chosen.listing())
        note("\nThis was a preview: nothing was changed. To clean up, close darktable and run it again with --preview FALSE.")
        sys.exit(EXIT_OK)
    ready = len(chosen.plans[compare.READY])
    if ready and darktable_is_open():
        fail(CLOSE_DARKTABLE)
    failed = run_clean_up(paths["--working-folder-path"], chosen, say)
    for dng in chosen.missing:
        say(f"{selection.shown(dng, chosen.folder)}: in the list, but there is no such DNG file")
    alone = len(chosen.plans[compare.WAITING]) + len(chosen.plans[compare.STUCK]) + len(chosen.others)
    say(f"Cleaned up {ready - failed}, failed {failed}, left alone {alone}.")
    if alone:
        note("To see why photos were left alone, run it with --preview TRUE.")
    sys.exit(EXIT_FAILED if failed or chosen.missing else EXIT_OK)


def ignore(args, why: str, options: dict) -> list:
    """Set the options that were given back to their defaults, so nothing later acts on them. options maps each to its
    default. Returns the line that tells about it, if there is anything to tell."""
    names = {option: option[2:].replace("-", "_") for option in options}
    given = [option for option, default in options.items() if getattr(args, names[option]) not in ("", default)]
    for option in given:
        setattr(args, names[option], options[option])
    return [f"Ignored, because {why}: {', '.join(given)}"] if given else []


LOOKS = {"--light": "as the JPG", "--color": "as the JPG", "--detail": "as the JPG"}


def settle_conflicts(args) -> list:
    """Options that contradict each other don't stop the run, as a script launcher keeps old values: the one that comes
    first here wins, and the others are ignored. --preview TRUE needs no rule, as it only lists what any of them would do.
    Returns the lines that tell about it."""
    told = []
    if args.clean_up_looks is True:
        told += ignore(args, "--clean-up-looks TRUE doesn't match photos",
                       {"--compare-looks": "", **LOOKS, "--redo-matched": False, "--replace-existing-edits": False})
    if args.compare_looks:
        told += ignore(args, "--compare-looks chooses the looks", LOOKS)
    if args.dng_file_paths:
        told += ignore(args, "--dng-file-paths chooses the photos",
                       {"--start-date": "", "--end-date": "", "--maximum-photos": "", "--include-subfolders": False})
    if args.start_date and args.end_date and args.start_date > args.end_date:
        # ignoring either date would take in photos that nobody asked for
        args.start_date, args.end_date = args.end_date, args.start_date
        told.append(f"--start-date is after --end-date, so they are swapped: {args.start_date} to {args.end_date}")
    return told


def open_window(parser: ArgumentParser, args) -> int:
    """Show the window until it is closed, with the package's Python when this isn't it. Returns the exit code."""
    for option, value in vars(args).items():
        check_quotes(parser, "--" + option.replace("_", "-"), value)
    try:
        python = window_python()
    except NoPython as exc:
        fail(str(exc))
    if os.path.normcase(os.path.abspath(python)) != os.path.normcase(os.path.abspath(sys.executable)):
        return subprocess.call([python, "-I", os.path.abspath(__file__)] + sys.argv[1:])
    import window
    return window.open_window(args)


def main():
    """Open the window, show the preview, or edit the photos."""
    tolerant_output()
    parser = make_parser()
    args = parser.parse_args()
    if args.gui is True:
        sys.exit(open_window(parser, args))
    ignored = settle_conflicts(args)
    preview = args.preview is not False
    paths = checked_paths(parser, args, needed_paths(args, {} if preview or args.clean_up_looks is True else NEEDED_TO_EDIT))
    for line in ignored:
        note(line)
    if args.clean_up_looks is True:
        clean_up(paths, args, preview)
    chosen = select(paths, args)
    if args.dng_file_paths:
        note("Photos:         only those in --dng-file-paths")
    if "--photo-folder-path" in paths:
        note(f"{'Photo folder:  ' if args.dng_file_paths else 'Photos:        '} {paths['--photo-folder-path']}")
    note(f"Working folder: {paths['--working-folder-path']}")
    if args.start_date or args.end_date:
        note(f"Taken:          {args.start_date or 'any day'} to {args.end_date or 'any day'}")
    if chosen_looks(args):
        note(f"Look:           {', '.join(chosen_looks(args))}")
    if args.compare_looks:
        note("Versions:       " + ", ".join([compare.PLAIN] + [compare.title(look) for look in compare.parse(args.compare_looks)]))
    note("")
    if preview:
        show_preview(paths, args, chosen)
        sys.exit(EXIT_OK)
    edited = "Edits to replace" if chosen.replace else "Needing your permission"
    note(f"To edit: {len(chosen.ready)}. {edited}: {len(chosen.permission)}. "
         f"Matched before: {len(chosen.matched)}.")
    # photos that were asked for by name and can't be matched are worth a word, and count as failed
    unusable = chosen.unusable() if args.dng_file_paths else []
    for why, names in unusable:
        say("\n  ".join([f"{why}: {len(names)}"] + names))
    if not chosen.ready and not chosen.permission:
        note("There is nothing to edit. Run it with --preview TRUE to see why.")
        sys.exit(EXIT_FAILED if unusable else EXIT_OK)
    try:
        folder = setup_working_folder(paths["--working-folder-path"])
    except OSError as exc:
        parser.error(f"cannot use {args.working_folder_path} as the working folder ({exc})")
    code = subprocess.call(editor_command(paths, folder, args), cwd=folder)
    sys.exit(code or (EXIT_FAILED if unusable else EXIT_OK))


if __name__ == "__main__":
    main()
