#!/usr/bin/env python3
"""The English builder in a window: what "Build English.bat" opens.

    python x360/x360_gui.py

Pick the Xbox 360 game with one Browse button: its disc image (.iso), or the
default.xex of the extracted folder (a typed folder works too; the Steam
folder is found by itself) and where to save (the game goes into a new
"Muv-Luv English" folder there, or, with the tick box, a "Muv-Luv English.iso"
disc image for iso2god), press Build, and watch the steps of x360_prepare.py
tick off; "Open folder" shows the result. It runs exactly the build x360_prepare.py runs (same steps, same tools,
same output), only with a window instead of console lines. Uses tkinter, which
comes with Python, so nothing extra needs installing.
"""
from __future__ import annotations
import repo  # noqa: F401

import argparse
import os
import queue
import sys
import threading
import time
from pathlib import Path

import x360_disc
import x360_prepare as prep

PAD = 12
SPIN = "◐◓◑◒"
GREEN, RED, BLUE, GREY = "#1a7f37", "#c62828", "#1565c0", "#8a8a8a"


class QueueReport:
    """run_steps' reporter for the window: hands each event to the main thread."""

    def __init__(self, q: queue.Queue):
        self.q = q

    def start(self, s, total):
        self.q.put(("start", s))

    def done(self, s, total):
        self.q.put(("done", s))

    def failed(self, s, total):
        self.q.put(("failed", s))

    def tick(self, running):
        pass


def failed_section(n: int, lines: int = 20) -> str:
    """The end of step n's part of the build log."""
    try:
        text = prep.LOG.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    part, keep = [], False
    for line in text.splitlines():
        if line.startswith("===== ["):
            keep = line.startswith(f"===== [{n}/")
        elif keep:
            part.append(line)
    return "\n".join(part[-lines:])


class App:
    def __init__(self, root):
        import tkinter as tk
        from tkinter import ttk
        self.tk, self.ttk = tk, ttk
        self.root = root
        root.title("Muv-Luv English builder")
        root.resizable(False, False)
        self._styles()
        self.building = False
        self.closing = False
        self.worker = None
        self.result = None   # the finished build: the game folder, or the disc image
        self.iso = None

        main = ttk.Frame(root, padding=PAD)
        main.grid(sticky="nsew")
        ttk.Label(main, text="Muv-Luv English builder", style="Title.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(main, style="Note.TLabel",
                  text="Builds the English Xbox 360 Muv-Luv from your own 360 and Steam copies.\n"
                       "Your game files are only read; nothing in them is changed.").grid(
            row=1, column=0, sticky="w", pady=(2, PAD))
        self._folders_box(main)
        self._steps_box(main)
        self._details_box(main)
        self._bottom_bar(main)

        root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.iso_changed()
        self.build_btn.focus_set()

    def _styles(self) -> None:
        style = self.ttk.Style(self.root)
        if "vista" in style.theme_names():
            style.theme_use("vista")
        base = ("Segoe UI", 10)
        style.configure(".", font=base)
        style.configure("Title.TLabel", font=("Segoe UI Semibold", 15))
        style.configure("Note.TLabel", foreground="#555555")
        style.configure("Hint.TLabel", foreground=RED, font=("Segoe UI", 9))
        style.configure("Build.TButton", font=("Segoe UI Semibold", 10), padding=(18, 4))

    def _folders_box(self, main) -> None:
        """The 360 game, Steam and Save to pickers, and the disc image tick box."""
        tk, ttk = self.tk, self.ttk
        box = ttk.LabelFrame(main, text=" Game files ", padding=(PAD, 6, PAD, PAD))
        box.grid(row=2, column=0, sticky="ew")
        box.columnconfigure(1, weight=1)
        saved = prep.saved_folders()
        x360 = saved.get("x360", "") if saved.get("x360") and prep.is_x360(Path(saved["x360"])) else ""
        steam = saved.get("steam", "") if saved.get("steam") and prep.is_steam(Path(saved["steam"])) else ""
        if not steam:
            found = prep.find_steam()
            steam = str(found) if found else ""
        self.vars, self.marks, self.hints, self.inputs = {}, {}, {}, []
        rows = (("x360", "Xbox 360 game", x360, "the disc image (.iso), or default.xex in the extracted folder"),
                ("steam", "Steam folder", steam, "Muv-Luv on Steam (found by itself if installed)"),
                ("out", "Save to", saved.get("location") or str(repo.ROOT), ""))
        for i, (key, label, value, tip) in enumerate(rows):
            r = i * 2
            ttk.Label(box, text=label).grid(row=r, column=0, sticky="w", padx=(0, 8), pady=(6, 0))
            var = tk.StringVar(value=value)
            entry = ttk.Entry(box, textvariable=var, width=58)
            entry.grid(row=r, column=1, sticky="ew", pady=(6, 0))
            btns = ttk.Frame(box)
            btns.grid(row=r, column=2, padx=(6, 0), pady=(6, 0), sticky="e")
            btn = ttk.Button(btns, text="Browse…",
                             command=self.browse_x360 if key == "x360" else lambda k=key, t=label: self.browse(k, t))
            btn.pack(side="left")
            mark = ttk.Label(box, width=2, anchor="center", font=("Segoe UI Symbol", 12))
            mark.grid(row=r, column=3, padx=(6, 0), pady=(6, 0))
            hint = ttk.Label(box, text=tip, style="Note.TLabel", font=("Segoe UI", 9))
            hint.grid(row=r + 1, column=1, columnspan=3, sticky="w")
            self.vars[key], self.marks[key], self.hints[key] = var, mark, (hint, tip)
            self.inputs += [entry, btn]
            var.trace_add("write", lambda *_: self.validate())
        self.iso_var = tk.BooleanVar(value=bool(saved.get("iso")))
        iso_box = ttk.Checkbutton(box, variable=self.iso_var, command=self.iso_changed,
                                  text="Make a disc image (.iso) instead of a folder, to convert with iso2god")
        iso_box.grid(row=len(rows) * 2, column=1, columnspan=3, sticky="w", pady=(8, 0))
        self.inputs.append(iso_box)

    def _steps_box(self, main) -> None:
        """One row per build step: a state glyph, its number and title, a timer."""
        ttk = self.ttk
        steps_box = ttk.LabelFrame(main, text=" Steps ", padding=(PAD, 6, PAD, PAD))
        steps_box.grid(row=3, column=0, sticky="ew", pady=(PAD, 0))
        steps_box.columnconfigure(2, weight=1)
        self.rows = {}
        names, _ = prep.make_steps(Path("."), Path("."), Path("."), iso=Path("x.iso"))   # every step there is
        for s in names:
            glyph = ttk.Label(steps_box, text="○", width=2, anchor="center", foreground=GREY,
                              font=("Segoe UI Symbol", 11))
            glyph.grid(row=s.n, column=0, pady=1)
            number = ttk.Label(steps_box, text=f"{s.n}.", width=3, anchor="e")
            number.grid(row=s.n, column=1)
            title = ttk.Label(steps_box, text=s.title)
            title.grid(row=s.n, column=2, sticky="w", padx=(4, 0))
            clock = ttk.Label(steps_box, text="", width=6, anchor="e", font=("Consolas", 10))
            clock.grid(row=s.n, column=3, sticky="e")
            self.rows[s.n] = {"glyph": glyph, "title": title, "clock": clock, "state": "todo", "t0": None,
                              "widgets": (glyph, number, title, clock)}
        self.iso_step = max(self.rows)   # shown only when a disc image is made

    def _details_box(self, main) -> None:
        """The end of the failed step's log, shown after a failed build."""
        tk, ttk = self.tk, self.ttk
        self.details = ttk.Frame(main)
        self.details.grid(row=4, column=0, sticky="ew", pady=(PAD, 0))
        self.details.columnconfigure(0, weight=1)
        self.text = tk.Text(self.details, height=10, width=80, wrap="none", font=("Consolas", 9),
                            relief="solid", borderwidth=1, background="#fbfbfb")
        self.text.grid(row=0, column=0, sticky="ew")
        self.details.grid_remove()

    def _bottom_bar(self, main) -> None:
        """The status line and the Open log, Open folder and Build buttons."""
        ttk = self.ttk
        bar = ttk.Frame(main)
        bar.grid(row=5, column=0, sticky="ew", pady=(PAD, 0))
        bar.columnconfigure(0, weight=1)
        self.status = ttk.Label(bar, text="", wraplength=640, justify="left")
        self.status.grid(row=0, column=0, sticky="w")
        self.log_btn = ttk.Button(bar, text="Open log", command=lambda: os.startfile(prep.LOG))
        self.log_btn.grid(row=0, column=1, padx=(6, 0))
        self.log_btn.grid_remove()
        self.open_btn = ttk.Button(bar, text="Open folder", command=self.open_folder, state="disabled")
        self.open_btn.grid(row=0, column=2, padx=(6, 0))
        self.build_btn = ttk.Button(bar, text="Build", style="Build.TButton", command=self.build_or_cancel)
        self.build_btn.grid(row=0, column=3, padx=(6, 0))

    # ---- folders
    def path(self, key: str) -> Path:
        text = self.vars[key].get().replace("﻿", "").strip().strip('"').strip()
        p = Path(text) if text else Path("")
        if key == "x360":
            return prep.one_down(p, prep.is_x360)
        if key == "steam":
            return prep.one_down(p, prep.is_steam)
        return p

    def target(self) -> tuple[Path, Path | None]:
        """Where the build goes: the new game folder, and the disc image if one is made."""
        out = prep.result_folder(self.path("out"))
        return out, (prep.iso_path(out) if self.iso_var.get() else None)

    def iso_changed(self) -> None:
        for w in self.rows[self.iso_step]["widgets"]:
            w.grid() if self.iso_var.get() else w.grid_remove()
        self.validate()

    def browse(self, key: str, title: str) -> None:
        from tkinter import filedialog
        start = self.vars[key].get().strip() or str(Path.home())
        chosen = filedialog.askdirectory(parent=self.root, title=title, initialdir=start, mustexist=key != "out")
        if chosen:
            self.vars[key].set(str(Path(chosen)))
            p = self.path(key)
            if key != "out" and str(p) != str(Path(chosen)):
                self.vars[key].set(str(p))   # the game folder inside the chosen one

    def browse_x360(self) -> None:
        """One file dialog for both forms of the 360 game: its disc image, or the
        default.xex of the extracted folder (which stands for that folder)."""
        from tkinter import filedialog
        now = Path(self.vars["x360"].get().strip().strip('"') or Path.home())
        start = now.parent if now.is_file() else now
        chosen = filedialog.askopenfilename(
            parent=self.root, title="Xbox 360 Muv-Luv: the disc image (.iso), or default.xex in the extracted folder",
            initialdir=str(start) if start.is_dir() else str(Path.home()),
            filetypes=[("Disc image or default.xex", "*.iso default.xex"), ("All files", "*.*")])
        if chosen:
            p = Path(chosen)
            self.vars["x360"].set(str(p.parent if p.name.lower() == "default.xex" else p))

    def problems(self) -> dict:
        """Each folder's problem (a hint to show), or nothing for a good one."""
        out = {}
        x360, steam = self.path("x360"), self.path("steam")
        dest, iso = self.target()
        if not self.vars["x360"].get().strip():
            out["x360"] = "choose the game's disc image (.iso) or the folder with default.xex and game\\"
        elif prep.is_iso(x360):
            problem = x360_disc.iso_problem(x360)
            if problem:
                out["x360"] = problem
        elif not prep.is_x360(x360):
            out["x360"] = "no default.xex and game\\muvluv13.rio here (pick the .iso, or default.xex in the extracted folder)"
        elif not (x360 / "game" / "muvluv13.rio.002").exists():
            out["x360"] = "game\\muvluv13.rio.002 is missing from this folder"
        if not self.vars["steam"].get().strip():
            out["steam"] = "choose Steam's Muv-Luv folder (it holds muvluv16.rio)"
        elif not prep.is_steam(steam):
            out["steam"] = "needs muvluv16.rio and muvluv16.rio.ruo1 (the English overlay)"
        if not self.vars["out"].get().strip():
            out["out"] = "choose where the English game goes"
        elif "x360" not in out and "steam" not in out and dest.resolve() in (x360.resolve(), steam.resolve()):
            out["out"] = "must not be one of the game folders"
        elif iso is not None and "x360" not in out and iso.resolve() == x360.resolve():
            out["out"] = "the new disc image would replace your 360 disc image; pick another place"
        return out

    def validate(self) -> bool:
        problems = self.problems()
        for key, mark in self.marks.items():
            hint, tip = self.hints[key]
            if key in problems:
                mark.configure(text="✗", foreground=RED)
                hint.configure(text=problems[key], style="Hint.TLabel")
            else:
                mark.configure(text="✓" if key != "out" else "", foreground=GREEN)
                if key == "out":
                    folder, iso = self.target()
                    tip = f"the game goes into {iso or folder}"
                hint.configure(text=tip, style="Note.TLabel")
        if not self.building:
            self.build_btn.configure(state="disabled" if problems else "normal")
        return not problems

    # ---- the build
    def build_or_cancel(self) -> None:
        if self.building:
            self.cancel()
        else:
            self.build()

    def set_inputs(self, state: str) -> None:
        for w in self.inputs:
            w.configure(state=state)

    def build(self) -> None:
        from tkinter import messagebox
        if not self.validate():
            return
        x360, steam = self.path("x360"), self.path("steam")
        out, iso = self.target()
        problem = prep.check_folders(x360, steam, out, iso)
        if problem:
            messagebox.showerror("Can't build", problem, parent=self.root)
            return
        prep.save_folders(x360, steam, location=str(self.path("out")), iso=iso is not None)
        steps, env = prep.make_steps(x360, steam, out, iso=iso)
        prep.clear_regenerated(1)
        self.result, self.iso = iso or out, iso
        for row in self.rows.values():
            row.update(state="todo", t0=None)
            row["glyph"].configure(text="○", foreground=GREY)
            row["clock"].configure(text="")
        self.details.grid_remove()
        self.log_btn.grid_remove()
        self.open_btn.configure(state="disabled")
        self.set_inputs("disabled")
        self.building = True
        self.build_btn.configure(text="Cancel", state="normal")
        self.q: queue.Queue = queue.Queue()
        self.stop = threading.Event()
        self.t0 = time.time()

        def work():
            try:
                prep.run_steps(steps, env, False, report=QueueReport(self.q), stop=self.stop)
                self.q.put(("finished", None))
            except prep.BuildFailed as e:
                self.q.put(("stopped", e.step))
            except prep.BuildCancelled:
                self.q.put(("cancelled", None))
            except Exception as e:   # noqa: BLE001  (shown in the window)
                self.q.put(("error", repr(e)))
        self.worker = threading.Thread(target=work, daemon=True)
        self.worker.start()
        self.poll()

    def cancel(self) -> None:
        self.stop.set()
        self.build_btn.configure(text="Stopping…", state="disabled")
        self.status.configure(text="Stopping the build…")

    def poll(self) -> None:
        while True:
            try:
                event, arg = self.q.get_nowait()
            except queue.Empty:
                break
            self.handle(event, arg)
        if not self.building:
            return
        now = time.time()
        frame = SPIN[int(now * 4) % len(SPIN)]
        for row in self.rows.values():
            if row["state"] == "running":
                row["glyph"].configure(text=frame)
                row["clock"].configure(text=prep._clock(now - row["t0"]))
        if not self.stop.is_set():
            self.status.configure(text=f"Building… {prep._clock(now - self.t0)}   This takes a few minutes.")
        self.root.after(100, self.poll)

    def handle(self, event: str, arg) -> None:
        if event in ("start", "done", "failed"):
            row = self.rows[arg.n]
            if event == "start":
                row.update(state="running", t0=time.time())
                row["glyph"].configure(foreground=BLUE)
                return
            took = prep._clock(arg.ended - arg.started)
            row["state"] = event
            row["glyph"].configure(text="✓" if event == "done" else "✗",
                                   foreground=GREEN if event == "done" else RED)
            row["clock"].configure(text=took)
            return
        # the build is over
        self.building = False
        if event != "finished":
            prep.remove_partial_iso(self.iso)
        self.set_inputs("normal")
        self.build_btn.configure(text="Build")
        for row in self.rows.values():
            if row["state"] == "running":   # stopped with the build
                row["state"] = "stopped"
                row["glyph"].configure(text="–", foreground=GREY)
        took = prep._clock(time.time() - self.t0)
        if event == "finished":
            if self.iso:
                self.status.configure(text=f"Finished in {took}. Turn {self.iso.name} into Games on Demand "
                                           f"format with iso2god, then put the result on your Xbox.")
            else:
                self.status.configure(text=f"Finished in {took}. Put the newly created folder on your "
                                           f"Xbox and simply run default.xex.")
            self.open_btn.configure(state="normal")
        elif event == "cancelled":
            self.status.configure(text="The build was cancelled.")
        else:
            if event == "stopped":
                self.status.configure(text=f"The build stopped at step {arg.n} ({arg.error}). "
                                           f"The end of its log is below; the whole log is in \"{prep.LOG.name}\".")
                text = failed_section(arg.n)
            else:
                self.status.configure(text="The build stopped with an error.")
                text = arg
            self.text.configure(state="normal")
            self.text.delete("1.0", "end")
            self.text.insert("1.0", text)
            self.text.see("end")
            self.text.configure(state="disabled")
            self.details.grid()
            self.log_btn.grid()
        self.validate()
        if self.closing:
            self.root.destroy()

    def open_folder(self) -> None:
        """The game folder, or the folder holding the disc image with the image selected."""
        if self.result and self.result.exists():
            if self.result.is_file() and os.name == "nt":
                import subprocess
                subprocess.Popen(["explorer", "/select,", str(self.result)])
            else:
                os.startfile(self.result)

    def on_close(self) -> None:
        from tkinter import messagebox
        if not self.building:
            self.root.destroy()
            return
        if messagebox.askyesno("Stop the build?", "A build is running. Stop it and close?", parent=self.root):
            self.closing = True
            self.cancel()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--detach", action="store_true",
                    help="open the window under pythonw and return at once (what the .bat does)")
    if ap.parse_args().detach and os.name == "nt":
        import subprocess
        pyw = Path(sys.executable).with_name("pythonw.exe")
        if pyw.exists():
            subprocess.Popen([str(pyw), str(Path(__file__).resolve())], cwd=repo.ROOT, close_fds=True,
                             creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP)
            return 0
    if os.name == "nt":   # sharp text on scaled displays
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except (AttributeError, OSError):
            pass
    import tkinter as tk
    root = tk.Tk()
    App(root)
    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
