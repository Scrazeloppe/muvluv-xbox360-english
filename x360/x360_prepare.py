#!/usr/bin/env python3
"""Build the English Muv-Luv 360 from the player's own game files, in one command.

    python x360/x360_prepare.py [--x360 "<360 game>"] [--steam "<Steam Muv-Luv folder>"] [--out <folder>]

(or double-click "Build English.bat"). Steam is found by itself; the 360 game is
asked for once and remembered in data/x360_folders.json. OUT defaults to
"Muv-Luv English" next to this repository's folders.

<360 game> is the disc image (.iso) or a folder holding default.xex and game\\
(muvluv13.rio, .rio.002, .ici, .rfr); a disc image is unpacked into
output/x360_disc (x360_disc.py). <Steam Muv-Luv folder> holds muvluv16.rio, .rio.002
and .rio.ruo1. Both are only read, and the 360 files are checked against the
Japanese release (title ID and sha256) before anything else. Everything taken
from the games (both scripts, the image exports, the decrypted records) is
written to data/ and output/ on this machine and is never part of the
repository; only the code and our own data ship.

Steps (each is an ordinary script that can also be run by hand):
   1. the 360 files: unpack the disc image (if one was given), check the files
   2. Steam English: catalogue the overlay, extract its text, write the pairs
   3. 360 script: decrypt every script record, extract its text
   4. image exports of both games (the menu-art generators read them)
   5. menu art: the English menu images, generated from those exports
   6. the English cockpit movies: Steam's clips decoded and encoded as WMV9
      (x360_movies.py; kept Japanese if Windows can't encode WMV)
   7. the patched game files (English script, choices, system text, images,
      fonts), then the patched default.xex
   8. the English movies put in, then every other game file (the other movies
      included) copied unchanged, so OUT is complete
   9. (--iso only) the finished game written as one disc image
Steps 1 and 2 start together; 3, 4 and 6 wait for 1, 5 for 4, 7 for 1-5, 8 for 6 and 7.
--from N starts at step N (the earlier outputs must exist).
"""
from __future__ import annotations
import repo  # noqa: F401

import argparse
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import x360_disc
import x360_movies

X = Path(__file__).resolve().parent


LOG = repo.ROOT / "build log.txt"   # every tool's own output; the screen shows one line per step
TTY = sys.stdout is not None and sys.stdout.isatty()   # no stdout at all under pythonw (the GUI)
try:   # a console that can't show a character prints '?' instead of crashing
    sys.stdout.reconfigure(errors="replace")
    sys.stderr.reconfigure(errors="replace")
except AttributeError:
    pass
# without a console of our own (the GUI under pythonw), each console tool started
# would open a window of its own; this keeps them hidden
NO_WINDOW = subprocess.CREATE_NO_WINDOW if os.name == "nt" and sys.stdout is None else 0


class BuildFailed(Exception):
    """A step failed; .step is the Step (its error, its times)."""

    def __init__(self, step):
        super().__init__(f"step {step.n} failed: {step.error}")
        self.step = step


class BuildCancelled(Exception):
    """The build was stopped from outside (run_steps' stop event)."""


def _width() -> int:
    """The live line's width: one less than the console's, so it never wraps (a
    wrapped line can't be rewritten in place and would print a new line each tick)."""
    return max(20, shutil.get_terminal_size((80, 24)).columns - 1)


def _kill_tree(proc) -> None:
    """Stop a step's tool and the worker processes it started (killing only the tool
    leaves its workers running, holding the step's log open)."""
    if os.name == "nt":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=NO_WINDOW)
    else:
        proc.kill()


def _clock(s: float) -> str:
    return f"{int(s) // 60}:{int(s) % 60:02d}"


class Step:
    """One step: its jobs (argument lists for python, or callables taking the log)
    run one after another, in a thread of their own, into a log of their own."""

    def __init__(self, n: int, title: str, short: str, jobs: list, needs: tuple = ()):
        self.n, self.title, self.short, self.jobs, self.needs = n, title, short, jobs, needs
        self.proc = None
        self.error = None
        self.started = self.ended = None
        self.log = LOG.with_name(f"build log {n}.tmp")

    def run(self, env: dict, verbose: bool) -> None:
        self.started = time.time()
        try:
            with open(self.log, "w", encoding="utf-8") as log:
                for job in self.jobs:
                    if callable(job):
                        log.write(f"> {job.__name__}\n")
                        log.flush()
                        job(log)
                        continue
                    log.write("> " + " ".join(str(a) for a in job) + "\n")
                    log.flush()
                    out = None if verbose else log
                    self.proc = subprocess.Popen([sys.executable, *map(str, job)], cwd=repo.ROOT, env=env,
                                                 stdout=out, stderr=subprocess.STDOUT if out else None,
                                                 stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
                    if self.proc.wait():
                        self.error = f"exit code {self.proc.returncode}"
                        return
        except Exception as e:   # noqa: BLE001  (shown with the log, the build stops)
            self.error = repr(e)
        finally:
            self.ended = time.time()


class ConsoleReport:
    """run_steps' console output: one line per finished step, and a live line with the
    steps still running. Each method gets the step concerned and the step count."""

    def __init__(self, verbose: bool):
        self.live = TTY and not verbose
        self.t0 = time.time()
        self.shown = 0   # length of the live line on screen now

    def status(self, text: str = "") -> None:
        """Rewrite the live line in place: \\r, the new text, and spaces over what is
        left of the old one. Kept short, so it never wraps (a wrapped line can't be
        rewritten and would print a new line each time)."""
        text = text[:min(60, _width())]
        print("\r" + text + " " * max(0, self.shown - len(text)) + ("\r" if not text else ""), end="", flush=True)
        self.shown = len(text)

    def start(self, s, total: int) -> None:
        if not self.live:
            print(f"[{s.n}/{total}] {s.title} ...", flush=True)

    def done(self, s, total: int) -> None:
        if self.live:
            self.status()
        print(f"[{s.n}/{total}] {s.title} ... done ({_clock(s.ended - s.started)})", flush=True)

    def failed(self, s, total: int) -> None:
        """Called while the other steps still run, so the log's end is the failed step's."""
        if self.live:
            self.status()
        print(f"[{s.n}/{total}] {s.title} ... FAILED after {_clock(s.ended - s.started)}\n", flush=True)
        lines = LOG.read_text(encoding="utf-8", errors="replace").splitlines()
        print("Last lines of the log:\n  " + "\n  ".join(lines[-20:]))

    def tick(self, running: list) -> None:
        """Every half second, with the steps running now (in step order)."""
        if self.live and running:
            self.status(f"  {_clock(time.time() - self.t0)}  working on: {', '.join(s.short for s in running)}")


def run_steps(steps: list, env: dict, verbose: bool, report=None, stop=None) -> None:
    """Start each step as soon as the steps it needs are done (independent steps run
    side by side; every step still gets exactly the inputs it got when run in order).
    report (default: ConsoleReport) hears of each step starting, finishing or failing.
    On a failure the other steps are stopped and BuildFailed raised; when the stop
    event (a threading.Event) is set, the running steps are stopped and BuildCancelled
    raised."""
    import threading
    report = report or ConsoleReport(verbose)
    total = max(s.n for s in steps)
    done: set = set()   # a step skipped by --from counts as done (it is not in steps)
    todo = list(steps)
    running: dict = {}
    with open(LOG, "w", encoding="utf-8") as log:
        def finish(s):
            log.write(f"\n===== [{s.n}/{total}] {s.title}\n")
            if s.log.exists():
                log.write(s.log.read_text(encoding="utf-8", errors="replace"))
                try:
                    s.log.unlink()
                except OSError:   # a stopped step whose thread still holds it open
                    pass
            log.flush()
        try:
            while todo or running:
                for s in [s for s in todo if all(d in done or d not in {x.n for x in steps} for d in s.needs)]:
                    todo.remove(s)
                    th = threading.Thread(target=s.run, args=(env, verbose), daemon=True)
                    running[s.n] = (s, th)
                    report.start(s, total)
                    th.start()
                time.sleep(0.5)
                if stop is not None and stop.is_set():
                    raise BuildCancelled()
                for n, (s, th) in list(running.items()):
                    if th.is_alive():
                        continue
                    del running[n]
                    finish(s)
                    if s.error:
                        report.failed(s, total)
                        raise BuildFailed(s)
                    done.add(n)
                    report.done(s, total)
                report.tick([s for s, _ in sorted(running.values(), key=lambda v: v[0].n)])
        finally:
            for s, _ in running.values():   # stop what is still running after a failure / Ctrl-C
                if s.proc and s.proc.poll() is None:
                    _kill_tree(s.proc)
            for s, th in running.values():
                th.join(timeout=10)
                finish(s)


def copy_untouched(src: Path, out: Path, log=sys.stdout) -> None:
    """Copy every game file the patch does not write (movie/, the .rip files, nxeart,
    AvatarAssetPack, $SystemUpdate ...), so OUT is a complete game folder. Real
    copies, never hard links: nothing written to OUT may reach the player's files."""
    n = 0
    ours = {src / x360_disc.MARKER, src / x360_disc.BUSY}   # an unpacked disc image's bookkeeping
    for f in src.rglob("*"):
        dst = out / f.relative_to(src)
        if f.is_file() and f not in ours and not dst.exists():
            dst.parent.mkdir(parents=True, exist_ok=True)
            part = dst.with_name(dst.name + ".partial")   # a stopped build leaves no cut-short file
            shutil.copy2(f, part)
            os.replace(part, dst)
            n += 1
    print(f"copied {n} untouched game files to {out}", file=log, flush=True)


STEAM_APP = "802880"   # Muv-Luv on Steam
FOLDERS = repo.DATA / "x360_folders.json"   # the folders this machine used last time
OUT_NAME = "Muv-Luv English"
DEFAULT_OUT = repo.ROOT / OUT_NAME
DISC = x360_disc.DISC   # where a disc image is unpacked
ISO_BUILD = repo.OUTPUT / "x360_iso_build"   # the game folder a disc image is made from (always ours to replace)


def result_folder(location: Path) -> Path:
    """The folder the English game goes into when `location` is picked: a new
    "Muv-Luv English" folder there, or location itself if it already has that name."""
    return location if location.name.lower() == OUT_NAME.lower() else location / OUT_NAME


def iso_path(out: Path) -> Path:
    """The disc image made instead of the folder out: "<out>.iso" beside it."""
    return out.with_name(out.name + ".iso")


def remove_partial_iso(iso: Path | None) -> None:
    """After a stopped or failed build: the half-written image x360_xiso.py leaves
    when it is killed (it writes "<image>.partial" and renames it when complete)."""
    if iso is not None:
        iso.with_name(iso.name + ".partial").unlink(missing_ok=True)


def find_steam() -> Path | None:
    """The Steam Muv-Luv folder: Steam's path from the registry, every library in
    libraryfolders.vdf, then the app's manifest names the install folder."""
    import re
    roots = []
    try:
        import winreg
        for hive, key in ((winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam"),
                          (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam")):
            try:
                with winreg.OpenKey(hive, key) as k:
                    for name in ("SteamPath", "InstallPath"):
                        try:
                            roots.append(Path(winreg.QueryValueEx(k, name)[0]))
                        except OSError:
                            pass
            except OSError:
                pass
    except ImportError:
        pass
    roots += [Path(r"C:\Program Files (x86)\Steam"), Path.home() / ".steam" / "steam"]
    libs = []
    for r in roots:
        vdf = r / "steamapps" / "libraryfolders.vdf"
        libs.append(r)
        if vdf.exists():
            libs += [Path(p.replace("\\\\", "\\")) for p in
                     re.findall(r'"path"\s+"([^"]+)"', vdf.read_text(encoding="utf-8", errors="replace"))]
    for lib in libs:
        acf = lib / "steamapps" / f"appmanifest_{STEAM_APP}.acf"
        if acf.exists():
            m = re.search(r'"installdir"\s+"([^"]+)"', acf.read_text(encoding="utf-8", errors="replace"))
            if m and (lib / "steamapps" / "common" / m.group(1) / "muvluv16.rio").exists():
                return lib / "steamapps" / "common" / m.group(1)
    return None


def is_iso(p: Path) -> bool:
    return p.suffix.lower() == ".iso" and p.is_file()


def is_x360(p: Path) -> bool:
    """A 360 game folder, or an Xbox disc image (its contents are checked later)."""
    if is_iso(p):
        return x360_disc.is_iso(p)
    return (p / "default.xex").exists() and (p / "game" / "muvluv13.rio").exists()


def x360_files(x360: Path) -> Path:
    """The folder the build reads the 360 files from: x360, or where its disc image is unpacked."""
    return DISC if is_iso(x360) else x360


def is_steam(p: Path) -> bool:
    return (p / "muvluv16.rio").exists() and (p / "muvluv16.rio.ruo1").exists()


def one_down(p: Path, check) -> Path:
    """p, or the only subfolder or disc image in it that passes check (an extracted
    disc's folder, the folder an .iso was saved in)."""
    if check(p) or not p.is_dir():
        return p
    try:
        subs = [s for s in p.iterdir() if (s.is_dir() or is_iso(s)) and check(s)]
    except OSError:
        return p
    return subs[0] if len(subs) == 1 else p


def ask(prompt: str, check, hint: str) -> Path:
    while True:
        try:
            text = input(prompt)
        except EOFError:
            raise SystemExit("\nno folder given")
        text = text.replace("﻿", "").strip().strip('"').strip()
        if not text:
            continue
        p = one_down(Path(text), check)
        if check(p):
            return p
        print(f"  that folder doesn't look right: {hint}")


def pick_folders(a) -> None:
    """Fill a.x360 / a.steam: the command line, else last time's, else find or ask."""
    saved = saved_folders()
    if a.x360 is None and saved.get("x360") and is_x360(Path(saved["x360"])):
        a.x360 = Path(saved["x360"])
    if a.steam is None and saved.get("steam") and is_steam(Path(saved["steam"])):
        a.steam = Path(saved["steam"])
    if a.steam is None:
        a.steam = find_steam()
        if a.steam:
            print(f"Steam Muv-Luv found: {a.steam}")
        else:
            a.steam = ask("Steam Muv-Luv folder (holds muvluv16.rio): ", is_steam,
                          "it needs muvluv16.rio and muvluv16.rio.ruo1 (the English overlay)")
    if a.x360 is None:
        a.x360 = ask("Xbox 360 Muv-Luv: the disc image (.iso), or the folder with default.xex and game\\: ",
                     is_x360, "give the game's .iso file, or a folder with default.xex and game\\muvluv13.rio")
    a.x360, a.steam = one_down(a.x360, is_x360), one_down(a.steam, is_steam)
    problem = check_folders(a.x360, a.steam, a.out)
    if problem:
        raise SystemExit(problem)
    save_folders(a.x360, a.steam)


def saved_folders() -> dict:
    """Last time's folders ({"x360": ..., "steam": ...}), or {}."""
    import json
    try:
        return json.loads(FOLDERS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_folders(x360: Path, steam: Path, **more) -> None:
    """Remember the game folders (and the window's other choices, `more`)."""
    import json
    saved = saved_folders()
    saved.update({"x360": str(x360), "steam": str(steam)}, **more)
    FOLDERS.parent.mkdir(exist_ok=True)
    FOLDERS.write_text(json.dumps(saved, indent=1), encoding="utf-8")


def check_folders(x360: Path, steam: Path, out: Path, iso: Path | None = None) -> str | None:
    """What is wrong with these folders (a message), or None if a build can start.
    (Whether the 360 files are the right ones is step 1's check: it hashes them.)"""
    if is_iso(x360):
        problem = x360_disc.iso_problem(x360)
        if problem:
            return f"{x360}: {problem}"
    elif not is_x360(x360):
        return f"{x360}: no default.xex and game\\muvluv13.rio there"
    if not is_steam(steam):
        return f"{steam}: no muvluv16.rio and muvluv16.rio.ruo1 there"
    if out.resolve() in (x360.resolve(), steam.resolve(), DISC.resolve(), ISO_BUILD.resolve()):
        return "the output folder must not be one of the game folders"
    if iso is not None and iso.resolve() == x360.resolve():
        return "the disc image to make must not be the 360 disc image it is made from"
    need = [steam / "muvluv16.rio", steam / "muvluv16.rio.ruo1"]
    if not is_iso(x360):
        need += [x360 / "default.xex", x360 / "game" / "muvluv13.rio", x360 / "game" / "muvluv13.rio.002"]
    for p in need:
        if not p.exists():
            return f"missing {p}"
    return None


def make_steps(x360: Path, steam: Path, out: Path, debug_menu: bool = False,
               iso: Path | None = None) -> tuple[list, dict]:
    """The build's steps and the environment its tools run with. x360 is the 360
    game folder or its disc image. With iso, the game is built in ISO_BUILD and a
    ninth step writes it as the disc image iso (then deletes ISO_BUILD); out is unused."""
    if iso is not None:
        out = ISO_BUILD
    src = x360_files(x360)   # the 360 files the steps after the first read
    game = src / "game"
    data, output = repo.DATA, repo.OUTPUT
    env = {"MUVLUV_STEAM": str(steam), "MUVLUV360_GAME": str(game),
           "MUVLUV_STEAM_RIO": str(steam / "muvluv16.rio"), "MUVLUV_STEAM_DIR": str(steam)}
    env = {**os.environ, **env, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8",
           "PYTHONUNBUFFERED": "1"}   # the log keeps output and errors in order
    def install_movies(log):
        x360_movies.install(out, log=log)
    install_movies.__name__ = "install_english_movies"
    def copy_the_rest(log):
        copy_untouched(src, out, log)
    copy_the_rest.__name__ = "copy_untouched"
    def fresh_iso_build(log):   # nothing from an earlier, stopped build goes into the image
        if ISO_BUILD.exists():
            shutil.rmtree(ISO_BUILD)
            print(f"emptied {ISO_BUILD}", file=log, flush=True)
    fresh_iso_build.__name__ = "empty_iso_build_folder"
    def remove_iso_build(log):
        shutil.rmtree(ISO_BUILD)
        print(f"removed {ISO_BUILD}", file=log, flush=True)
    remove_iso_build.__name__ = "remove_iso_build_folder"
    # what each step reads: 1 the 360 disc image or folder; 2 the Steam overlay; 3
    # the 360 archive; 4 both archives' images; 5 the output of 4 (and our own
    # tables); 6 Steam's archive and the 360 movies; 7 everything 1-5 wrote; 8 the
    # 360 files and the output of 6 and 7 (it copies what 7 left out). Every step
    # reading 360 files waits for 1.
    check = ([[X / "x360_disc.py", "extract", x360, "--out", src]] if is_iso(x360) else []) \
        + [[X / "x360_disc.py", "check", src]]
    steps = [
        Step(1, "Checking the Xbox 360 files", "360 check", check),
        Step(2, "Reading the English script from Steam", "Steam script", [
            [X / "overlay_crsa_inventory.py", "--ruo", steam / "muvluv16.rio.ruo1",
             "--output", data / "overlay-crsa-catalog.json"],
            [X / "steam_text_parallel.py", "--inventory", data / "overlay-crsa-catalog.json",
             "--volume", f"muvluv16-overlay={steam / 'muvluv16.rio.ruo1'}", "--game-id", "muvluv",
             "--local-output", data / "overlay-local-audit.csv"],
            [X / "export_script.py", data / "overlay-local-audit.csv"],
        ]),
        Step(3, "Reading the Xbox 360 script", "360 script", [
            [X / "x360_dump_crsa.py", game / "muvluv13.rio", game / "muvluv13.rio.002", "--out", data / "x360_plain"],
            [X / "x360_extract_text.py", data / "x360_plain", "--out", data / "x360_script.tsv"],
        ], needs=(1,)),
        Step(4, "Reading the menu images", "menu images", [
            [X / "x360_images.py", game, output / "x360_images",
             "--only", data / "x360_menu_art_inputs.json", "x360"],
            [X / "x360_images.py", steam, output / "steam_images", "--volume", "s=muvluv16.rio",
             "--only", data / "x360_menu_art_inputs.json", "steam"],
        ], needs=(1,)),
        Step(5, "Drawing the English menus", "menus", [[X / "x360_menu_art.py"]], needs=(4,)),
        Step(6, "Making the English cockpit movies", "movies", [
            [X / "x360_movies.py", steam / "muvluv16.rio", game]], needs=(1,)),
        Step(7, "Writing the English game files (the longest step)", "game files", ([fresh_iso_build] if iso else []) + [
            [X / "x360_patch.py", game, "--out", out] + (["--debug-menu"] if debug_menu else []),
            [X / "x360_xex.py", src / "default.xex", out / "default.xex"],
        ], needs=(1, 2, 3, 4, 5)),
        Step(8, "Copying the movies and other game files", "copying", [install_movies, copy_the_rest],
             needs=(6, 7)),
    ]
    if iso is not None:
        steps.append(Step(9, "Making the disc image (.iso)", "disc image", [
            [X / "x360_xiso.py", "create", ISO_BUILD, iso], remove_iso_build], needs=(8,)))
    return steps, env


def clear_regenerated(start: int = 1) -> None:
    """Make data/ and output/, and delete last run's files that a step from `start`
    on writes but whose tool refuses to overwrite them (a rebuild, a second run or
    after updating the patch, regenerates them)."""
    data = repo.DATA
    data.mkdir(exist_ok=True)
    repo.OUTPUT.mkdir(exist_ok=True)
    regenerated = {
        2: [data / "overlay-crsa-catalog.json"]
           + [data / f"script_{k}" for k in ("en.txt", "jp.txt", "pairs.tsv", "pairs.json")],
        3: [data / "x360_script.tsv"],
    }
    for n, paths in regenerated.items():
        if n >= start:
            for p in paths:
                p.unlink(missing_ok=True)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--x360", type=Path,
                    help="the 360 disc image (.iso) or a folder with default.xex and game/ (asked if left out)")
    ap.add_argument("--steam", type=Path, help="Steam Muv-Luv folder (found if left out)")
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT,
                    help="output folder (gets default.xex and game/)")
    ap.add_argument("--iso", action="store_true",
                    help='make a disc image "<OUT>.iso" (for iso2god) instead of the folder OUT')
    ap.add_argument("--from", dest="start", type=int, default=1)
    ap.add_argument("--debug-menu", action="store_true", help="testing only")
    ap.add_argument("--verbose", action="store_true", help="show every tool's output instead of one line per step")
    a = ap.parse_args()
    iso = iso_path(a.out) if a.iso else None
    pick_folders(a)
    if iso is not None and iso.resolve() == a.x360.resolve():
        raise SystemExit("the disc image to make must not be the 360 disc image it is made from")
    steps, env = make_steps(a.x360, a.steam, a.out, a.debug_menu, iso)
    result = iso or a.out
    clear_regenerated(a.start)
    print("Building the English Muv-Luv. This takes a few minutes.")
    print(f"  Xbox 360 game:  {a.x360}\n  Steam files:    {a.steam}\n  Result:         {result}\n")
    started = time.time()
    try:
        run_steps([s for s in steps if s.n >= a.start], env, a.verbose)
    except (BuildFailed, KeyboardInterrupt):
        remove_partial_iso(iso)
        raise SystemExit(f"\nThe build stopped. The whole log is in {LOG}")
    print(f"\nFinished in {_clock(time.time() - started)}. Your English game is in:\n  {result}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
