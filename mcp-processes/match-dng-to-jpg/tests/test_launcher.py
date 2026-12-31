"""The launching script, run as a user would. No darktable needed."""
import csv
import importlib.util
import os
import re
import subprocess
import sys

import pytest

PROCESS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.environ.get("APP_SCRIPT") or os.path.join(PROCESS, "match-dng-to-jpg.py")
sys.path[:0] = [PROCESS, os.path.join(os.path.dirname(PROCESS), "common")]
import app_base  # noqa: E402

# loaded by its path: pytest has a module of this name already, made from the folder's
spec = importlib.util.spec_from_file_location("launching_script", os.path.join(PROCESS, "match-dng-to-jpg.py"))
launcher = importlib.util.module_from_spec(spec)
spec.loader.exec_module(launcher)

FILES = {"--darktable-mcp-file-path": "dark table/darktable-mcp.exe"}


def run(*args):
    """Output is read in the computer's own encoding, which is what a redirected script writes on Windows."""
    return subprocess.run([sys.executable, SCRIPT, *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          universal_newlines=True, timeout=60)


PATHS = ("--working-folder-path", "--photo-folder-path", *FILES)


def add_pair(folder, n):
    for end in ("RAW-01.COVER.jpg", "RAW-02.ORIGINAL.dng"):
        open(os.path.join(folder, f"PXL_{n}.{end}"), "wb").close()


@pytest.fixture
def options(tmp_path):
    """Every needed option to edit a folder with one photo, with files that exist, and a working folder that doesn't yet."""
    out = {"--preview": "FALSE", "--working-folder-path": str(tmp_path / "data & settings é"), "--photo-folder-path": str(tmp_path / "my photos")}
    (tmp_path / "my photos" / "sub").mkdir(parents=True)
    add_pair(tmp_path / "my photos", 1)
    for option, name in FILES.items():
        path = tmp_path / name
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(b"")
        out[option] = str(path)
    return out


def flat(options, **more):
    return [x for kv in dict(options, **more).items() for x in kv]


def passed_on(options, **more):
    """The options that the launching script gives editor.py."""
    args = launcher.make_parser().parse_args(flat(options, **more))
    command = launcher.editor_command({k: v for k, v in options.items() if k.endswith("path")}, options["--working-folder-path"], args)
    return set(command[command.index(os.path.join(PROCESS, "editor.py")) + 1:])


def test_paths_and_choices_reach_the_editor(options):
    given = passed_on(options, **{"--include-subfolders": "TRUE", "--maximum-photos": "3", "--use-gpu": "FALSE"})
    assert {f"{option}={options[option]}" for option in PATHS} <= given
    assert {"--include-subfolders=TRUE", "--redo-matched=FALSE", "--maximum-photos=3", "--start-date=", "--end-date=", "--use-gpu=FALSE"} <= given
    assert "--use-gpu=TRUE" in passed_on(options, **{"--use-gpu": ""})


@pytest.mark.parametrize("subfolders, photos", [("FALSE", 1), ("TRUE", 2)])
def test_every_photo_is_tried(options, subfolders, photos):
    """The stand-in for darktable can't be started, so each photo fails, and the exit code and the report say so."""
    add_pair(os.path.join(options["--photo-folder-path"], "sub"), 2)
    r = run(*flat(options, **{"--include-subfolders": subfolders}))
    assert r.returncode == 1 and f"Saved 0, skipped or failed {photos}." in r.stdout, r.stdout + r.stderr
    assert f"{photos} of {photos}" in r.stdout
    work = options["--working-folder-path"]
    with open(os.path.join(work, "Match DNG to JPG report.csv"), encoding="utf-8-sig", newline="") as fh:
        assert [line["Result"] for line in csv.DictReader(fh)] == ["Failed"] * photos
    assert not os.listdir(os.path.join(work, "tmp"))
    assert not [f for f in os.listdir(options["--photo-folder-path"]) if f.endswith(".xmp")]


def test_every_missing_path_is_named(options):
    """Left out, or passed blank as a script launcher does for an empty box."""
    for args in ([], [x for option in PATHS for x in (option, "")]):
        r = run("--preview", "FALSE", *args)
        assert r.returncode == 2 and all(option in r.stderr for option in PATHS), r.stderr
        r = run(*args)
        assert r.returncode == 2 and "needed: --working-folder-path, --photo-folder-path\n" in r.stderr


def test_working_folder_is_needed(options):
    r = run(*flat({k: v for k, v in options.items() if k != "--working-folder-path"}))
    assert r.returncode == 2 and "needed: --working-folder-path\n" in r.stderr


@pytest.mark.parametrize("option", ["--photo-folder-path", *FILES])
def test_needed_paths(options, option):
    r = run(*flat({k: v for k, v in options.items() if k != option}))
    assert r.returncode == 2 and option in r.stderr
    r = run(*flat(options, **{option: options[option] + "-gone"}))
    assert r.returncode == 1 and option in r.stderr
    assert not os.path.exists(options["--working-folder-path"])


@pytest.mark.parametrize("args", [("D:\\Photos",), ("--redo-matched",), ("--use-gpu", "TRUE", "--use-gpu", "TRUE"),
                                  ("--photo-folder", "x"), ("--redo-matched", "maybe"),
                                  ("--start-date", "22/12/2026"), ("--end-date", "2026-02-30"), ("--maximum-photos", "0"),
                                  ("--start-date", "2026-12-23", "--end-date", "2026-12-22")])
def test_mistakes(options, args):
    assert run(*flat(options), *args).returncode == 2


@pytest.mark.parametrize("option", ["--photo-folder-path", "--working-folder-path"])
def test_backslash_before_the_closing_quote(options, option):
    r = run(*flat(options, **{option: 'D:\\Photos" --use-gpu FALSE'}))
    assert r.returncode == 2 and "leave out the backslash" in r.stderr


def test_preview_is_the_default_and_changes_nothing(options):
    before = sorted(os.listdir(options["--photo-folder-path"]))
    for extra in ([], ["--preview", ""], ["--preview", "TRUE"]):
        r = run("--photo-folder-path", options["--photo-folder-path"], "--working-folder-path", options["--working-folder-path"], *extra)
        assert r.returncode == 0, r.stderr
        assert "Will be edited: 1\n  PXL_1.RAW-02.ORIGINAL.dng  (no XMP sidecar yet)" in r.stdout
        assert "nothing was changed" in r.stderr and "--darktable-mcp-file-path" in r.stderr
        assert not os.path.exists(options["--working-folder-path"])
        assert sorted(os.listdir(options["--photo-folder-path"])) == before


def test_nothing_to_edit_starts_nothing(options):
    for name in os.listdir(options["--photo-folder-path"]):
        if name.endswith(".jpg"):
            os.remove(os.path.join(options["--photo-folder-path"], name))
    r = run(*flat(options))   # the stand-in for darktable can't be run, so starting it would fail
    assert r.returncode == 0 and "nothing to edit" in r.stderr
    assert not os.path.exists(options["--working-folder-path"])


def test_replacing_existing_edits_is_a_choice(options):
    """The yes can only come from the command line or the window, and the default is to ask."""
    with open(os.path.join(options["--photo-folder-path"], "PXL_1.RAW-02.ORIGINAL.dng.xmp"), "w", encoding="utf-8") as fh:
        fh.write("not an XMP file, so nobody knows who made it")
    for value, listed, passed in (("", "edited only if you say Yes: 1", "FALSE"), ("FALSE", "edited only if you say Yes: 1", "FALSE"),
                                  ("TRUE", "those edits will be replaced, as --replace-existing-edits says: 1", "TRUE")):
        r = run(*flat(options, **{"--preview": "TRUE", "--replace-existing-edits": value}))
        assert r.returncode == 0 and listed in r.stdout, r.stdout + r.stderr
        assert f"--replace-existing-edits={passed}" in passed_on(options, **{"--replace-existing-edits": value})


def test_command_line_rules():
    with open(SCRIPT, encoding="utf-8") as fh:
        source = fh.read()
    assert re.findall(r'add_argument\("(--[\w-]+)"', source)[:4] == [   # a script launcher shows them in this order
        "--preview", "--working-folder-path", "--photo-folder-path", "--darktable-mcp-file-path"]
    assert app_base.unwritten_choices(SCRIPT) == []
    assert launcher.version_problems(launcher.APP_VERSION, launcher.APP_UPDATED, launcher.APP_PAGE_URL) == []
    r = run("--help")
    assert r.returncode == 0 and r.stdout.rstrip().endswith(launcher.brand_line())


def test_no_path_is_built_in():
    for folder, dirs, files in os.walk(os.path.dirname(PROCESS)):
        dirs[:] = [d for d in dirs if d not in ("tests", "python", "__pycache__")]
        for name in files:
            if name.endswith(".py"):
                with open(os.path.join(folder, name), encoding="utf-8") as fh:
                    found = re.findall(r'[A-Z]:\\(?!Photos\b|\\Photos\b)[^"\s]+', fh.read())
                assert not found, (name, found)
