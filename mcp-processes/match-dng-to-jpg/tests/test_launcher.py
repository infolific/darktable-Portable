"""The launching script and the server's MCP side, run as a user or KoboldCpp would. No darktable needed."""
import importlib.util
import json
import os
import re
import stat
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

FILES = {"--darktable-mcp-file-path": "dark table/darktable-mcp.exe", "--koboldcpp-file-path": "kobold/koboldcpp.exe",
         "--model-file-path": "models/Qwen3.8-27B-Q4_K_M.gguf", "--vision-model-file-path": "models/mmproj.gguf"}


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


def read(options, name):
    with open(os.path.join(options["--working-folder-path"], name), encoding="utf-8") as fh:
        return json.load(fh)


def rpc(options, *messages):
    """Start the server as mcp.json says, send messages and return the results."""
    entry = read(options, "mcp.json")["mcpServers"]["match-dng-to-jpg"]
    text = "".join(json.dumps(dict(m, jsonrpc="2.0", id=i)) + "\n" for i, m in enumerate(messages))
    r = subprocess.run([entry["command"], *entry["args"]], input=text, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                       encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr
    return [json.loads(line)["result"] for line in r.stdout.splitlines()]


def test_paths_reach_the_server(options):
    r = run(*flat(options, **{"--start-koboldcpp": "FALSE", "--include-subfolders": "TRUE"}))
    assert r.returncode == 0, r.stderr
    args = read(options, "mcp.json")["mcpServers"]["match-dng-to-jpg"]["args"]
    for option in ("--working-folder-path", "--photo-folder-path", "--darktable-mcp-file-path"):
        assert f"{option}={options[option]}" in args
    assert "--include-subfolders=TRUE" in args and "--redo-matched=FALSE" in args
    assert "--model-name=Qwen3.8-27B-Q4_K_M" in args
    session = read(options, "agent-session.json")
    assert session["workdir"] == options["--working-folder-path"]
    assert tuple(session["tool_confirmation"]) == launcher.TOOL_NAMES


@pytest.mark.parametrize("subfolders, ready", [("FALSE", 1), ("TRUE", 2)])
def test_server_scans_the_folder_given(options, subfolders, ready):
    add_pair(os.path.join(options["--photo-folder-path"], "sub"), 2)
    run(*flat(options, **{"--start-koboldcpp": "FALSE", "--include-subfolders": subfolders}))
    info, listed, scan = rpc(options, {"method": "initialize"}, {"method": "tools/list"},
                             {"method": "tools/call", "params": {"name": "start_folder", "arguments": {}}})
    assert info["serverInfo"] == {"name": "match-dng-to-jpg", "version": launcher.APP_VERSION}
    assert tuple(t["name"] for t in listed["tools"]) == launcher.TOOL_NAMES
    found = json.loads(scan["content"][0]["text"])
    assert (found["folder"], found["ready_to_match"]) == (options["--photo-folder-path"], ready)
    assert not [f for f in os.listdir(os.path.join(options["--working-folder-path"], "tmp"))]


def test_agent_cannot_choose_another_folder(options, tmp_path):
    run(*flat(options, **{"--start-koboldcpp": "FALSE"}))
    r, = rpc(options, {"method": "tools/call", "params": {"name": "start_folder", "arguments": {"folder": str(tmp_path)}}})
    assert r["isError"]


@pytest.mark.skipif(os.name == "nt", reason="the stand-in for koboldcpp.exe is a shell script")
def test_koboldcpp_is_started_with_the_paths(options):
    exe = options["--koboldcpp-file-path"]
    with open(exe, "w") as fh:
        fh.write('#!/bin/sh\npwd > called.txt\nprintf "%s\\n" "$@" >> called.txt\nexit 3\n')
    os.chmod(exe, os.stat(exe).st_mode | stat.S_IXUSR)
    r = run(*flat(options, **{"--context-size": "32768", "--port": "5050"}))
    assert r.returncode == 1 and "exit code 3" in r.stderr
    work = options["--working-folder-path"]
    with open(os.path.join(work, "called.txt"), encoding="utf-8") as fh:
        cwd, *argv = fh.read().splitlines()
    assert os.path.realpath(cwd) == os.path.realpath(work)
    given = dict(zip(argv, argv[1:]))
    assert given["--model"] == options["--model-file-path"] and given["--mmproj"] == options["--vision-model-file-path"]
    assert given["--contextsize"] == "32768" and given["--port"] == "5050" and given["--host"] == "127.0.0.1"
    assert given["--mcpfile"] == os.path.join(work, "mcp.json")


def test_every_missing_path_is_named(options):
    """Left out, or passed blank as a script launcher does for an empty box."""
    for args in ([], [x for option in PATHS for x in (option, "")]):
        r = run("--preview", "FALSE", *args)
        assert r.returncode == 2 and all(option in r.stderr for option in PATHS), r.stderr
        r = run("--preview", "FALSE", "--use-ai", "FALSE", *args)
        assert r.returncode == 2 and "--koboldcpp" not in r.stderr and "--darktable-mcp-file-path" in r.stderr
        r = run(*args)
        assert r.returncode == 2 and "needed: --working-folder-path, --photo-folder-path\n" in r.stderr


def test_working_folder_is_needed(options):
    r = run(*flat({k: v for k, v in options.items() if k != "--working-folder-path"}))
    assert r.returncode == 2 and "needed: --working-folder-path\n" in r.stderr


@pytest.mark.skipif(os.name != "nt", reason="consoles are Windows's")
def test_koboldcpp_gets_a_console_when_output_is_captured(tmp_path):
    """A script launcher runs the script with its output in a pipe, but the agent needs a console to type in."""
    child = "import sys; open('seen.txt', 'w').write(f'{sys.stdin.isatty()} {sys.stdout.isatty()}')"
    code = f"import sys, koboldcpp; sys.exit(koboldcpp.run([sys.executable, '-c', {child!r}], {str(tmp_path)!r}))"
    r = subprocess.run([sys.executable, "-c", code], cwd=os.path.dirname(app_base.__file__), stdin=subprocess.DEVNULL,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr
    assert (tmp_path / "seen.txt").read_text() == "True True"


@pytest.mark.parametrize("option", ["--photo-folder-path", *FILES])
def test_needed_paths(options, option):
    r = run(*flat({k: v for k, v in options.items() if k != option}))
    assert r.returncode == 2 and option in r.stderr
    r = run(*flat(options, **{option: options[option] + "-gone"}))
    assert r.returncode == 1 and option in r.stderr
    assert not os.path.exists(options["--working-folder-path"])


@pytest.mark.parametrize("args", [("D:\\Photos",), ("--redo-matched",), ("--port", "0"), ("--port", "1", "--port", "2"),
                                  ("--photo-folder", "x"), ("--redo-matched", "maybe"),
                                  ("--start-date", "22/12/2026"), ("--end-date", "2026-02-30"), ("--maximum-photos", "0"),
                                  ("--start-date", "2026-12-23", "--end-date", "2026-12-22")])
def test_mistakes(options, args):
    assert run(*flat(options), *args).returncode == 2


@pytest.mark.parametrize("option", ["--photo-folder-path", "--working-folder-path"])
def test_backslash_before_the_closing_quote(options, option):
    r = run(*flat(options, **{option: 'D:\\Photos" --port 5002'}))
    assert r.returncode == 2 and "leave out the backslash" in r.stderr


def test_preview_is_the_default_and_changes_nothing(options):
    before = sorted(os.listdir(options["--photo-folder-path"]))
    for extra in ([], ["--preview", ""], ["--preview", "TRUE"]):
        r = run("--photo-folder-path", options["--photo-folder-path"], "--working-folder-path", options["--working-folder-path"], *extra)
        assert r.returncode == 0, r.stderr
        assert "Will be edited: 1\n  PXL_1.RAW-02.ORIGINAL.dng  (no XMP sidecar yet)" in r.stdout
        assert "nothing was changed" in r.stderr and "--model-file-path" in r.stderr
        assert not os.path.exists(options["--working-folder-path"])
        assert sorted(os.listdir(options["--photo-folder-path"])) == before


def test_nothing_to_edit_starts_nothing(options):
    for name in os.listdir(options["--photo-folder-path"]):
        if name.endswith(".jpg"):
            os.remove(os.path.join(options["--photo-folder-path"], name))
    r = run(*flat(options))   # the stand-in for KoboldCpp can't be run, so starting it would fail
    assert r.returncode == 0 and "nothing to edit" in r.stderr
    assert not os.path.exists(options["--working-folder-path"])


def test_choices_reach_the_server(options):
    run(*flat(options, **{"--start-koboldcpp": "FALSE", "--maximum-photos": "3"}))
    args = read(options, "mcp.json")["mcpServers"]["match-dng-to-jpg"]["args"]
    assert {"--maximum-photos=3", "--start-date=", "--end-date=", "--use-ai=TRUE"} <= set(args)


def test_replacing_existing_edits_is_a_choice(options):
    """The yes can only come from the command line or the window, and the default is to ask."""
    with open(os.path.join(options["--photo-folder-path"], "PXL_1.RAW-02.ORIGINAL.dng.xmp"), "w", encoding="utf-8") as fh:
        fh.write("not an XMP file, so nobody knows who made it")
    for value, listed, passed in (("", "edited only if you say Yes: 1", "FALSE"), ("FALSE", "edited only if you say Yes: 1", "FALSE"),
                                  ("TRUE", "those edits will be replaced, as --replace-existing-edits says: 1", "TRUE")):
        r = run(*flat(options, **{"--preview": "TRUE", "--replace-existing-edits": value}))
        assert r.returncode == 0 and listed in r.stdout, r.stdout + r.stderr
        r = run(*flat(options, **{"--start-koboldcpp": "FALSE", "--replace-existing-edits": value}))
        assert ("Edits to replace: 1" if passed == "TRUE" else "Needing your permission: 1") in r.stderr
        args = read(options, "mcp.json")["mcpServers"]["match-dng-to-jpg"]["args"]
        assert f"--replace-existing-edits={passed}" in args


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
