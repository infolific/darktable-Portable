"""
What every process here shares with the owner's other apps: the command line, console output, the working folder and
JSON files.

The blocks are exact copies from the app-templates repository (github.com/infolific/app-templates). Change them there,
then run its tools/check_copies.py --app-folder-path <this repository> --update TRUE.
"""
from __future__ import annotations

import argparse
import configparser
import json
import math
import os
import sys
import tempfile
import time

APP_ID = "mcp-process"   # only names the INI file of the block's Settings class, which no process uses


# >>> copied from shared/command_line.py block command-line
TRUE_WORDS = ("true", "1", "yes", "on")
FALSE_WORDS = ("false", "0", "no", "off")
EXIT_USAGE = 2   # a mistake on the command line; 1 means the task itself couldn't be done


def tolerant_output():
    """Replace characters the console can't show instead of crashing on them (a Windows console, or output
    redirected to a file, uses a legacy code page, and a file name may be in another script). Call it first thing in
    main(), in every app whose command line prints: one print of a folder's name can end a scheduled run half done.
    Without a console (pythonw.exe) there are no streams, and it does nothing."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass


def yes_no(text: str):
    """argparse type of a yes/no option: TRUE or FALSE (or 1/0, YES/NO, ON/OFF, in any case). Blank stays blank."""
    if text == "":
        return ""
    if text.lower() in TRUE_WORDS:
        return True
    if text.lower() in FALSE_WORDS:
        return False
    raise argparse.ArgumentTypeError(f"takes TRUE or FALSE, not {text!r}")


yes_no.choices = ("TRUE", "FALSE")


def one_of(*choices):
    """argparse type of an option whose value is one of choices, compared without regard to case. Blank stays
    blank."""
    def convert(text: str) -> str:
        """The choice text names, as the app spells it."""
        if text == "":
            return ""
        for c in choices:
            if text.lower() == c.lower():
                return c
        raise argparse.ArgumentTypeError(f"takes one of {', '.join(choices)}, not {text!r}")
    convert.choices = choices
    return convert


def number(lo: float, hi: float, kind=float):
    """argparse type of a number option (float, or int with kind=int) from lo to hi. Blank stays blank."""
    def convert(text: str):
        """The number text gives, checked against the range."""
        if text == "":
            return ""
        try:
            n = kind(text)
        except ValueError:
            raise argparse.ArgumentTypeError(f"takes a number, not {text!r}") from None
        if not lo <= n <= hi:
            raise argparse.ArgumentTypeError(f"must be from {lo:g} to {hi:g}, not {text}")
        return n
    return convert


class HelpFormatter(argparse.RawDescriptionHelpFormatter):
    """--help: the description and epilog keep their line breaks, each option's help keeps its own (each line wrapped
    on its own, so a value's description can start a line), and ends with its default, unless the default is blank."""

    def __init__(self, prog, **kwargs):
        """argparse's formatter, with room for an option such as --working-folder-path FOLDER beside its help."""
        kwargs.setdefault("max_help_position", 32)
        super().__init__(prog, **kwargs)

    def _get_help_string(self, action):
        """The option's help text, with its default added."""
        text = action.help or ""
        default = action.default
        if not action.option_strings or "%(default)" in text or default in (None, "", argparse.SUPPRESS):
            return text
        return f"{text} (default: %(default)s)"

    def _split_lines(self, text, width):
        """An option's help as lines: each line the text breaks is wrapped on its own, rather than run together."""
        lines = []
        for line in text.splitlines():
            lines += super()._split_lines(line, width) or [""]
        return lines


class Choices(tuple):
    """An option's choices as they are typed (TRUE and FALSE; auto and wide), which --help and script launchers show,
    while argparse checks the value its type made of them (True and False), and blank, which stays blank."""

    def __new__(cls, texts, convert):
        """The choices texts, each also converted by the option's type for the check."""
        self = super().__new__(cls, texts)
        self.values = [convert(t) for t in texts]
        return self

    def __contains__(self, value):
        """Whether value, already converted by the option's type, is blank or one of the choices."""
        return value == "" or value in self.values


class StoreOnce(argparse.Action):
    """argparse's store, except that an option given twice is a mistake instead of the last one silently winning."""

    def __call__(self, parser, namespace, values, option_string=None):
        """Keep the value, unless the option was given already in this parse."""
        if self.dest in parser.given:
            parser.error(f"{option_string} is given twice")
        parser.given.add(self.dest)
        setattr(namespace, self.dest, values)


class ArgumentParser(argparse.ArgumentParser):
    """argparse as every app uses it: named options only, each with one value (a type from yes_no, one_of or number
    checks it), blank ("") for an option that isn't given, no positional arguments, no abbreviations, and every
    mistake reported by usage_error. An option with a set of values lists them in choices=, written out in the
    add_argument call, so that script launchers (Scriptary) offer them as buttons instead of a text box."""

    def __init__(self, app_name: str, **kwargs):
        """app_name names the app in the message box shown when there's no console; the rest goes to argparse."""
        kwargs.setdefault("formatter_class", HelpFormatter)
        kwargs.setdefault("allow_abbrev", False)
        super().__init__(**kwargs)
        self.app_name = app_name
        self.given = set()
        self.register("action", None, StoreOnce)

    def add_argument(self, *names, **kwargs):
        """An option, --name VALUE, blank when not given unless default says otherwise. A positional argument, a bare
        switch or a list of values is refused: inputs are named options too. An option with choices and no type
        gets one_of(*choices), so its values match in any case."""
        return super().add_argument(*names, **self._checked(names, kwargs))

    def add_argument_group(self, *args, **kwargs):
        """A group of options under their own heading in --help, checked and given blank defaults like the parser's
        own: argparse's group has an add_argument of its own, which would skip them."""
        group = super().add_argument_group(*args, **kwargs)
        add = group.add_argument
        group.add_argument = lambda *names, **kw: add(*names, **self._checked(names, kw))
        return group

    @staticmethod
    def _checked(names, kwargs):
        """kwargs for an option, with a blank default added, and its choices set up (see _checked_choices); a
        positional argument, a bare switch or a list of values raises ValueError."""
        if kwargs.get("action") != "help":
            if not all(n.startswith("--") for n in names):
                raise ValueError(f"{names[0]}: every argument is a named option, --name VALUE, not a positional one")
            if "action" in kwargs or "nargs" in kwargs:
                raise ValueError(f"{names[0]}: every option takes exactly one value")
            ArgumentParser._checked_choices(names[0], kwargs)
            kwargs.setdefault("default", "")
        return kwargs

    @staticmethod
    def _checked_choices(name, kwargs):
        """Set up an option's choices: one_of(*choices) as its type when it has none, and Choices, so argparse checks
        the converted value. A yes_no or one_of option without choices=, choices that differ from its type's, a
        metavar (which would hide the choices in --help) or a default that isn't one of them raises ValueError."""
        kind, texts = kwargs.get("type"), kwargs.get("choices")
        wanted = getattr(kind, "choices", None)
        if texts is None:
            if wanted is not None:
                raise ValueError(f"{name}: write its values as choices={tuple(wanted)!r} in add_argument, so that "
                                 "script launchers offer them as buttons")
            return
        texts = tuple(texts)
        if wanted is not None and texts != tuple(wanted):
            raise ValueError(f"{name}: choices={texts!r} differ from its type's, {tuple(wanted)!r}")
        if "metavar" in kwargs:
            raise ValueError(f"{name}: leave out metavar; --help shows the choices instead")
        if kwargs.get("default", "") not in ("",) + texts:
            raise ValueError(f"{name}: the default is written as one of the choices {texts!r}, or left blank")
        if kind is None:
            kind = kwargs["type"] = one_of(*texts)
        kwargs["choices"] = Choices(texts, kind)

    def parse_known_args(self, args=None, namespace=None):
        """argparse's parsing, with no option given yet."""
        self.given = set()
        return super().parse_known_args(args, namespace)

    def error(self, message: str):
        """A mistake on the command line, reported by usage_error, with argparse's wording made plainer."""
        if message.startswith("argument ") and ": " in message:
            name, what = message[len("argument "):].split(": ", 1)
            message = f"{name} {what.replace('expected one argument', 'needs a value')}"
        elif message.startswith("unrecognized arguments: "):
            message = f"unknown option or unexpected argument: {message[len('unrecognized arguments: '):]}"
        usage_error(message, self.app_name)


def unwritten_choices(script_path: str) -> list:
    """The options in a script's add_argument calls whose choices= isn't written out as a tuple or list of texts
    (choices=MODES, choices=sorted(...)): Scriptary reads the source without running it, so it can offer only choices
    written out in the call as buttons. An app's tests check its launcher with this, which should give []."""
    import ast
    with open(script_path, encoding="utf-8") as fh:
        tree = ast.parse(fh.read())
    found = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and getattr(node.func, "attr", "") == "add_argument"):
            continue
        for kw in node.keywords:
            if kw.arg != "choices":
                continue
            value = kw.value
            written = isinstance(value, (ast.Tuple, ast.List)) and all(
                isinstance(e, ast.Constant) and isinstance(e.value, str) for e in value.elts)
            if not written:
                names = [a.value for a in node.args if isinstance(a, ast.Constant) and isinstance(a.value, str)]
                found.append(names[-1] if names else f"line {node.lineno}")
    return found


def usage_error(message: str, app_name: str):
    """Report a command-line mistake and exit with EXIT_USAGE. Started without a console (pythonw.exe, or a windowed
    executable) there is nowhere to print, and a mistyped option would make the app simply not appear, so it is said
    in a message box instead."""
    text = f"{message}\nUse --help for usage."
    if sys.stderr is None or sys.stdout is None:
        try:
            import tkinter
            from tkinter import messagebox
            root = tkinter.Tk()
            root.withdraw()
            messagebox.showerror(app_name, f"{app_name} did not start: {text}", parent=root)
            root.destroy()
        except Exception:
            pass
    else:
        print(f"Error: {text}", file=sys.stderr)
    sys.exit(EXIT_USAGE)
# <<< copied from shared/command_line.py block command-line


# >>> copied from command-line/console.py block console-output
# Exit codes, the same in every utility: scripts and scheduled tasks can rely on them. The third, EXIT_USAGE (2, the
# command line was wrong), is in the shared command-line block, with usage_error(). They say only whether the run
# worked: a run that finds nothing, or finds problems, did its task (0), and what it found goes on stdout.
EXIT_OK = 0          # the task was done
EXIT_FAILED = 1      # the task couldn't be done: a missing folder, a damaged or locked data file, a failed step


def say(text: str = ""):
    """A result: what the user asked for goes to stdout, so it can be piped or redirected. When the program reading
    it stops early (| more, say), stop quietly rather than with a traceback."""
    try:
        print(text, flush=True)
    except OSError as exc:
        # Windows reports a closed pipe as errno 22, invalid argument, more often than as a broken pipe.
        if not isinstance(exc, BrokenPipeError) and exc.errno != 22:
            raise
        # Point stdout at nowhere, so Python's own flush at exit doesn't fail again (as the Python docs advise).
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        sys.exit(EXIT_FAILED)


def note(text: str):
    """A message about the run (what is happening, where a file went): stderr, so it never mixes with results."""
    print(text, file=sys.stderr, flush=True)


def warn(text: str):
    """Something the user should know about, while the run goes on: stderr, starting with "Warning:"."""
    print(f"Warning: {text}", file=sys.stderr, flush=True)


def fail(text: str, code: int = EXIT_FAILED):
    """Stop with an error on stderr, starting with "Error:", and an exit code (1 unless told otherwise)."""
    print(f"Error: {text}", file=sys.stderr, flush=True)
    sys.exit(code)


class Progress:
    """A progress line on stderr, rewritten in place, for work that takes more than a moment. It only shows when
    stderr is a terminal, so redirected output and logs stay clean; finish() clears it."""

    def __init__(self, label: str, total: int):
        self.label, self.total, self.done = label, max(1, total), 0
        self.visible = sys.stderr.isatty()
        self._width = 0

    def step(self, n: int = 1):
        """Count n more items done and redraw the line."""
        self.done += n
        if self.visible:
            text = f"{self.label}: {self.done} of {self.total} ({100 * self.done // self.total}%)"
            sys.stderr.write("\r" + text.ljust(self._width))
            sys.stderr.flush()
            self._width = len(text)

    def finish(self):
        """Clear the line, so what follows starts on a clean line."""
        if self.visible and self._width:
            sys.stderr.write("\r" + " " * self._width + "\r")
            sys.stderr.flush()
# <<< copied from command-line/console.py block console-output


# >>> copied from shared/working_folder.py block working-folder
def default_working_folder() -> str:
    """Where settings and temporary files go unless --working-folder-path says otherwise: the folder of the running
    app, the one holding its executable when it is frozen (PyInstaller and the like), else its script (sys.argv[0],
    the launcher in an app split into a package), else the file holding this block (python -c, an interpreter)."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    script = sys.argv[0] if sys.argv and os.path.isfile(sys.argv[0]) else __file__
    return os.path.dirname(os.path.abspath(script))


def setup_working_folder(path: str) -> str:
    """Create the working folder and send this process's temporary files to its tmp folder."""
    path = os.path.abspath(os.path.expanduser(path))
    tmp = os.path.join(path, "tmp")
    os.makedirs(tmp, exist_ok=True)
    tempfile.tempdir = tmp
    return path


class Settings:
    """Settings kept as INI in the working folder, as <APP_ID>.ini. With no folder, nothing is saved. Every getter
    takes a fallback and checks the stored value, so a hand-edited or older file can never stop the app from
    starting."""

    def __init__(self, folder: str | None, file_name: str = ""):
        """Read the settings file from folder, if it is there: <APP_ID>.ini, or file_name when given (an app whose
        working folder is shared by several computers names it after the computer). A file that can't be read is
        reported (printed, and kept in self.problem) and ignored, and with no folder nothing is saved."""
        self.path = os.path.join(folder, file_name or APP_ID + ".ini") if folder else None
        # No interpolation, so a "%" in a stored path is read as it is.
        self.cp = configparser.ConfigParser(interpolation=None)
        self.problem = ""          # what went wrong reading the file, for a GUI app to show; "" when nothing did
        self._unopened = False     # the file is there but couldn't be opened, so save() must not replace it
        if self.path:
            self._read()

    def _read(self):
        """Read the file. One that is held for a moment (antivirus, a sync client) is tried for up to a second."""
        for wait in (0.1, 0.2, 0.3, 0.4, None):
            try:
                with open(self.path, "rb") as fh:
                    raw = fh.read()
                break
            except FileNotFoundError:
                return
            except OSError as exc:
                if wait is None:
                    self._unopened = True
                    self._report(f"Ignoring unreadable settings in {self.path} ({exc}). The file is left as it is, so "
                                 f"changes to the settings won't be saved this time.")
                    return
                time.sleep(wait)
        try:
            self.cp.read_string(raw.decode("utf-8-sig"))   # -sig: Notepad may start the file with a byte-order mark
        except (UnicodeDecodeError, configparser.Error) as exc:
            self.cp = configparser.ConfigParser(interpolation=None)
            kept = self._set_aside(raw)
            self._unopened = not kept
            self._report(f"Ignoring unreadable settings in {self.path} ({exc}). The app starts with its default "
                         + (f"settings, and the file was kept as {os.path.basename(kept)}." if kept else
                            "settings. The file couldn't be kept under another name, so it is left as it is and "
                            "changes to the settings won't be saved this time."))

    def _set_aside(self, raw: bytes) -> str:
        """Keep a damaged settings file as <name>.damaged-<date and time>.ini, so the next save doesn't destroy what
        the user may want from it: renamed, or copied when it can't be. Its new path, or "" when neither worked."""
        root, ext = os.path.splitext(self.path)
        kept = f"{root}.damaged-{time.strftime('%Y%m%d-%H%M%S')}{ext}"
        try:
            os.replace(self.path, kept)
        except OSError:
            try:
                with open(kept, "wb") as fh:
                    fh.write(raw)
            except OSError:
                return ""
        return kept

    def _report(self, message: str):
        """Print a problem with the file and keep it for the window (pythonw.exe has no console to print to)."""
        self.problem = message
        print(message, file=sys.stderr)

    def get_str(self, section: str, key: str, fallback: str, choices=None) -> str:
        """The stored text, or fallback when it is missing or, given choices, not one of them."""
        v = self.cp.get(section, key, fallback=None)
        if v is None or (choices is not None and v not in choices):
            return fallback
        return v

    def get_float(self, section: str, key: str, fallback, lo: float, hi: float):
        """The stored number, or fallback when it is missing, not a number, or outside lo..hi."""
        try:
            v = self.cp.getfloat(section, key, fallback=None)
        except ValueError:
            return fallback
        return v if v is not None and math.isfinite(v) and lo <= v <= hi else fallback

    def get_int(self, section: str, key: str, fallback, lo: int, hi: int):
        """The stored whole number, or fallback when it is missing, not a whole number, or outside lo..hi."""
        try:
            v = self.cp.getint(section, key, fallback=None)
        except ValueError:
            return fallback
        return v if v is not None and lo <= v <= hi else fallback

    def get_bool(self, section: str, key: str, fallback: bool) -> bool:
        """The stored yes/no (true/false, on/off, 1/0), or fallback when it is missing or unreadable."""
        try:
            v = self.cp.getboolean(section, key, fallback=None)
        except ValueError:
            return fallback
        return fallback if v is None else v

    def set(self, section: str, key: str, value):
        """Store a value (text, number or yes/no); it is written to disk by save()."""
        if not self.cp.has_section(section):
            self.cp.add_section(section)
        if isinstance(value, bool):
            value = "true" if value else "false"
        self.cp.set(section, key, str(value))

    def save(self) -> OSError | None:
        """Write the settings, through a temporary file of this save's own, so a crash never leaves a half-written
        one. A failure is printed and returned (None when saved, or with no folder), so a GUI app, which may have no
        console to print to, can show it. A file that couldn't be opened at the start isn't replaced: it still holds
        the user's settings, which this run never saw."""
        if not self.path:
            return None
        tmp = f"{self.path}.{os.urandom(4).hex()}.tmp"
        try:
            if self._unopened:
                raise OSError("it couldn't be read when the app started, so it is left as it is")
            # backslashreplace: half a surrogate pair (in an odd Windows file name) must not stop every other setting.
            with open(tmp, "w", encoding="utf-8", errors="backslashreplace") as fh:
                self.cp.write(fh)
                fh.flush()
                os.fsync(fh.fileno())   # on the disk before it replaces the old file (see write_text_file)
            for wait in (0.1, 0.2, 0.3, 0.4, None):
                try:
                    os.replace(tmp, self.path)
                    break
                except PermissionError:   # held for a moment (see write_text_file)
                    if wait is None:
                        raise
                    time.sleep(wait)
        except OSError as exc:
            try:
                os.remove(tmp)
            except OSError:
                pass
            print(f"Could not save settings to {self.path} ({exc})", file=sys.stderr)
            return exc
        return None
# <<< copied from shared/working_folder.py block working-folder


# >>> copied from shared/working_folder.py block json-data
class DataFileLocked(OSError):
    """A data file exists but can't be opened, for example while a sync client holds it. The app must not carry on
    as if the file were empty, or its next save would replace the user's data."""


def read_json(path: str, default, warn=None):
    """The data in a JSON file of the app's own (a library, a project, a history), or default when the file doesn't
    exist yet. A file that exists but isn't valid JSON is kept under a new name, <name>.damaged-<date and time>.json,
    so a later save can't destroy what's left of it, and default is returned with a warning: printed, and given to
    warn(message) too, for an app with a window to show (pythonw.exe has no console, so nobody sees what is printed).
    A file that exists but can't be opened raises DataFileLocked, and so does a damaged one that can't be kept."""
    try:
        with open(path, "rb") as fh:
            raw = fh.read()
    except FileNotFoundError:
        return default
    except OSError as exc:   # not os.path.exists, which says False for a file it isn't allowed to look at
        raise DataFileLocked(f"Cannot open {path} ({exc})") from exc
    try:
        return json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, ValueError) as exc:
        root, ext = os.path.splitext(path)
        kept = f"{root}.damaged-{time.strftime('%Y%m%d-%H%M%S')}{ext}"
        try:
            os.replace(path, kept)
        except OSError:   # held open by another program: a copy keeps it as well
            try:
                with open(kept, "wb") as fh:
                    fh.write(raw)
            except OSError as failed:
                raise DataFileLocked(f"{path} is damaged ({exc}) and can't be kept under another name ({failed})"
                                     ) from exc
        message = (f"{path} could not be read ({exc}); it was kept as {os.path.basename(kept)}, and the app starts "
                   f"without it.")
        print(message, file=sys.stderr)
        if warn is not None:
            warn(message)
        return default


def write_text_file(path: str, write, encoding: str = "utf-8", newline: str | None = None):
    """Write a text file the app or the user reads back (its data, a CSV, a report) whole or not at all: write(fh) gets
    the open file, and path is replaced only once everything is written. The temporary file is this save's own, so a
    window and a scheduled run saving at once don't write into each other's. It is flushed to the disk (fsync) before
    it replaces the old one: without that, a power cut or a system crash just after the save could leave the new name
    with none of its data. Half a surrogate pair (an emoji cut in two in a web page's data, an odd Windows file name),
    which UTF-8 can't hold, is written as an escape (\\ud83d). On Windows an antivirus program or a sync client can
    hold the old file for a moment, so replacing it is tried for up to a second. Raises OSError when it can't be
    written, leaving the old file as it was; the caller tells the user. For a CSV, newline="" and "utf-8-sig"."""
    # Named here, not by tempfile.mkstemp, which on Windows can try names for minutes in a folder it can't write to.
    tmp = f"{path}.{os.urandom(4).hex()}.tmp"
    try:
        with open(tmp, "w", encoding=encoding, errors="backslashreplace", newline=newline) as fh:
            write(fh)
            fh.flush()
            os.fsync(fh.fileno())
        for wait in (0.1, 0.2, 0.3, 0.4, None):
            try:
                os.replace(tmp, path)
                break
            except PermissionError:
                if wait is None:
                    raise
                time.sleep(wait)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


def write_json(path: str, data):
    """Write the app's data as JSON, through write_text_file, so a crash never leaves a half-written file. Half a
    surrogate pair is written as JSON's own escape, so read_json gives the same text back. Raises OSError when it can't
    be written; the caller tells the user."""
    def write(fh):
        """The data, readable by hand, ending in a line break."""
        json.dump(data, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    write_text_file(path, write)
# <<< copied from shared/working_folder.py block json-data
