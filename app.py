"""PS3 → Wallpaper Engine: a window that converts PS3 dynamic themes (.p3t) into Wallpaper Engine wallpapers."""
import json
import os
import queue
import sys
import tempfile
import threading
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from build import build, theme_info, ConvertError
from ps3theme import install as inst
from ps3theme import i18n
from ps3theme.i18n import tr

APP_TITLE = "PS3 → Wallpaper Engine"
SETTINGS = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "ps3theme2wallpaper", "settings.json")


def load_settings():
    try:
        with open(SETTINGS, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def save_settings(data):
    try:
        os.makedirs(os.path.dirname(SETTINGS), exist_ok=True)
        with open(SETTINGS, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=1)
    except OSError:
        pass


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(APP_TITLE)
        base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
        try:
            self.iconbitmap(os.path.join(base, "icon.ico"))
        except tk.TclError:
            pass
        self.geometry("1000x700")
        self.minsize(840, 580)
        self.settings = load_settings()
        i18n.set_language(self.settings.get("lang") or i18n.detect_language())
        self.q = queue.Queue()
        self.themes = []          # dicts: path, info, state (text key)
        self.preview_img = None
        self.busy = False
        self.finished = False      # the last conversion finished and no theme has been added since
        self.progress_value = 0.0
        self.last_folder = ""
        self.log_lines = []
        self.we_dir = inst.find_wallpaper_engine_projects()
        self.fw_var = tk.StringVar(value=self.settings.get("firmware") or inst.find_firmware())
        self.dest_mode = tk.StringVar(value=self.settings.get("dest") or ("we" if self.we_dir else "folder"))
        if self.dest_mode.get() == "we" and not self.we_dir:
            self.dest_mode.set("folder")
        self.folder_var = tk.StringVar(value=self.settings.get("folder") or
                                       os.path.join(os.path.expanduser("~"), "Desktop", tr("default_folder")))
        self.fw_var.trace_add("write", lambda *a: self.check_firmware())

        style = ttk.Style(self)
        if "vista" in style.theme_names():
            style.theme_use("vista")
        style.configure("Title.TLabel", font=("Segoe UI", 15, "bold"))
        style.configure("Hint.TLabel", foreground="#666")
        style.configure("Ok.TLabel", foreground="#1b7a2e")
        style.configure("Bad.TLabel", foreground="#b3261e")
        style.configure("Accent.TButton", font=("Segoe UI", 10, "bold"))
        self.frame = None
        self.build_ui()
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        self.after(100, self.poll)

    # ------------------------------------------------------------------ layout (rebuilt when the language changes)
    def build_ui(self):
        if self.frame is not None:
            self.frame.destroy()
        root = self.frame = ttk.Frame(self, padding=14)
        root.pack(fill="both", expand=True)
        root.columnconfigure(0, weight=1)
        root.rowconfigure(2, weight=1)

        head = ttk.Frame(root)
        head.grid(row=0, column=0, sticky="ew")
        head.columnconfigure(1, weight=1)
        ttk.Label(head, text=APP_TITLE, style="Title.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(head, text=tr("subtitle"), style="Hint.TLabel").grid(row=0, column=1, sticky="w", padx=14)
        ttk.Label(head, text=tr("language") + ":").grid(row=0, column=2, sticky="e")
        names = [n for _, n in i18n.LANGS]
        self.lang_box = ttk.Combobox(head, values=names, state="readonly", width=11)
        self.lang_box.set(dict(i18n.LANGS)[i18n.get_language()])
        self.lang_box.grid(row=0, column=3, padx=(6, 0))
        self.lang_box.bind("<<ComboboxSelected>>", self.on_language)

        # firmware
        fw = ttk.LabelFrame(root, text=tr("fw_frame"), padding=10)
        fw.grid(row=1, column=0, sticky="ew", pady=(12, 8))
        fw.columnconfigure(0, weight=1)
        ttk.Entry(fw, textvariable=self.fw_var).grid(row=0, column=0, sticky="ew")
        ttk.Button(fw, text=tr("browse"), command=self.pick_firmware).grid(row=0, column=1, padx=(8, 0))
        self.fw_status = ttk.Label(fw, text="")
        self.fw_status.grid(row=1, column=0, columnspan=2, sticky="w", pady=(6, 0))

        # themes + preview
        mid = ttk.Frame(root)
        mid.grid(row=2, column=0, sticky="nsew")
        mid.columnconfigure(0, weight=3)
        mid.columnconfigure(1, weight=2)
        mid.rowconfigure(0, weight=1)
        lf = ttk.LabelFrame(mid, text=tr("themes_frame"), padding=10)
        lf.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        lf.columnconfigure(0, weight=1)
        lf.rowconfigure(1, weight=1)
        bar = ttk.Frame(lf)
        bar.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        ttk.Button(bar, text=tr("add_themes"), command=self.add_themes).pack(side="left")
        ttk.Button(bar, text=tr("remove"), command=self.remove_selected).pack(side="left", padx=6)
        cols = ("name", "author", "kind", "state")
        self.tree = ttk.Treeview(lf, columns=cols, show="headings", selectmode="extended")
        for c, key, w in zip(cols, ("col_name", "col_author", "col_type", "col_state"), (230, 140, 90, 160)):
            self.tree.heading(c, text=tr(key))
            self.tree.column(c, width=w, anchor="w")
        self.tree.grid(row=1, column=0, sticky="nsew")
        sb = ttk.Scrollbar(lf, orient="vertical", command=self.tree.yview)
        sb.grid(row=1, column=1, sticky="ns")
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.bind("<<TreeviewSelect>>", self.on_select)
        pf = ttk.LabelFrame(mid, text=tr("preview_frame"), padding=10)
        pf.grid(row=0, column=1, sticky="nsew")
        pf.columnconfigure(0, weight=1)
        self.preview = ttk.Label(pf, text=tr("select_theme"), anchor="center", style="Hint.TLabel")
        self.preview.grid(row=0, column=0, sticky="nsew")
        self.preview_note = ttk.Label(pf, text="", style="Hint.TLabel", wraplength=330, justify="left")
        self.preview_note.grid(row=1, column=0, sticky="w", pady=(8, 0))

        # destination
        dst = ttk.LabelFrame(root, text=tr("dest_frame"), padding=10)
        dst.grid(row=3, column=0, sticky="ew", pady=8)
        dst.columnconfigure(1, weight=1)
        rb1 = ttk.Radiobutton(dst, text=tr("install_we"), value="we", variable=self.dest_mode)
        rb1.grid(row=0, column=0, sticky="w")
        ttk.Label(dst, text=self.we_dir or tr("we_missing"),
                  style="Hint.TLabel" if self.we_dir else "Bad.TLabel").grid(row=0, column=1, sticky="w", padx=8)
        if not self.we_dir:
            rb1.state(["disabled"])
        ttk.Radiobutton(dst, text=tr("save_folder"), value="folder", variable=self.dest_mode).grid(
            row=1, column=0, sticky="w", pady=(4, 0))
        ttk.Entry(dst, textvariable=self.folder_var).grid(row=1, column=1, sticky="ew", padx=8, pady=(4, 0))
        ttk.Button(dst, text=tr("browse"), command=self.pick_folder).grid(row=1, column=2, pady=(4, 0))

        # action + log
        act = ttk.Frame(root)
        act.grid(row=4, column=0, sticky="ew")
        act.columnconfigure(1, weight=1)
        self.convert_btn = ttk.Button(act, text=tr("done_btn") if self.finished else tr("convert"),
                                      style="Accent.TButton", command=self.convert)
        self.convert_btn.grid(row=0, column=0)
        if self.busy:
            self.convert_btn.state(["disabled"])
        self.progress = ttk.Progressbar(act, mode="determinate",
                                        maximum=max(1, len([t for t in self.themes if t["info"]["dynamic"]])))
        self.progress.grid(row=0, column=1, sticky="ew", padx=10)
        self.progress.configure(value=self.progress_value)
        self.open_btn = ttk.Button(act, text=tr("open_folder"), command=self.open_last,
                                   state="normal" if self.last_folder else "disabled")
        self.open_btn.grid(row=0, column=2)
        self.log_box = tk.Text(root, height=7, wrap="word", font=("Consolas", 9), relief="flat",
                               background="#f4f4f4")
        self.log_box.grid(row=5, column=0, sticky="ew", pady=(8, 0))
        self.log_box.insert("end", "".join(l + "\n" for l in self.log_lines))
        self.log_box.see("end")
        self.log_box.configure(state="disabled")

        # refill the list with the current language's texts
        self.iids = {}
        for t in self.themes:
            self.iids[self.tree.insert("", "end", values=self.row_values(t))] = t
        self.check_firmware()

    def row_values(self, t):
        return (t["info"]["name"], t["info"]["author"], tr("dynamic") if t["info"]["dynamic"] else tr("static"),
                tr(t["state"]))

    # ------------------------------------------------------------------ helpers
    def log(self, msg):
        self.log_lines.append(msg)
        self.log_box.configure(state="normal")
        self.log_box.insert("end", msg + "\n")
        self.log_box.see("end")
        self.log_box.configure(state="disabled")

    def persist(self):
        self.settings.update(lang=i18n.get_language(), firmware=self.fw_var.get().strip(),
                             dest=self.dest_mode.get(), folder=self.folder_var.get().strip())
        save_settings(self.settings)

    def on_close(self):
        self.persist()
        self.destroy()

    def on_language(self, _e=None):
        code = dict((n, c) for c, n in i18n.LANGS)[self.lang_box.get()]
        if code == i18n.get_language():
            return
        default_old = os.path.join(os.path.expanduser("~"), "Desktop", tr("default_folder"))
        i18n.set_language(code)
        if os.path.normcase(self.folder_var.get()) == os.path.normcase(default_old):
            self.folder_var.set(os.path.join(os.path.expanduser("~"), "Desktop", tr("default_folder")))
        self.persist()
        self.build_ui()

    def check_firmware(self):
        ok = inst.firmware_ok(self.fw_var.get().strip())
        if getattr(self, "fw_status", None) is not None and self.fw_status.winfo_exists():
            self.fw_status.configure(text=tr("fw_ok") if ok else tr("fw_bad"), style="Ok.TLabel" if ok else "Bad.TLabel")
        return ok

    def pick_firmware(self):
        d = filedialog.askdirectory(title=tr("dlg_firmware"))
        if d:
            self.fw_var.set(os.path.normpath(d))

    def pick_folder(self):
        d = filedialog.askdirectory(title=tr("dlg_folder"))
        if d:
            self.folder_var.set(os.path.normpath(d))
            self.dest_mode.set("folder")

    def add_themes(self):
        paths = filedialog.askopenfilenames(title=tr("dlg_themes"),
                                            filetypes=[(tr("dlg_themes"), "*.p3t"), (tr("ft_all"), "*.*")])
        for p in paths:
            if any(t["path"] == p for t in self.themes):
                continue
            try:
                info = theme_info(p)
            except Exception as e:
                messagebox.showerror(APP_TITLE, tr("err_read", file=os.path.basename(p), err=e))
                continue
            t = {"path": p, "info": info, "state": "ready" if info["dynamic"] else "no_dynamic"}
            self.themes.append(t)
            iid = self.tree.insert("", "end", values=self.row_values(t))
            self.iids[iid] = t
            self.tree.selection_set(iid)
            self.reset_finished()

    def reset_finished(self):
        """After a new theme is loaded the button goes back to "Convert" and the bar to zero."""
        if self.busy or not self.finished:
            return
        self.finished = False
        self.progress_value = 0.0
        self.progress.configure(value=0)
        self.convert_btn.configure(text=tr("convert"))

    def remove_selected(self):
        if self.busy:
            return
        for iid in self.tree.selection():
            t = self.iids.pop(iid, None)
            if t in self.themes:
                self.themes.remove(t)
            self.tree.delete(iid)
        self.preview.configure(image="", text=tr("select_theme"))
        self.preview_note.configure(text="")

    def on_select(self, _e=None):
        sel = self.tree.selection()
        if not sel or sel[0] not in self.iids:
            return
        t = self.iids[sel[0]]
        img = t["info"]["preview"]
        if img is not None:
            from PIL import ImageTk
            im = img.convert("RGB")
            im.thumbnail((340, 200))
            self.preview_img = ImageTk.PhotoImage(im)
            self.preview.configure(image=self.preview_img, text="")
        else:
            self.preview.configure(image="", text=tr("no_preview"))
        note = os.path.basename(t["path"]) + "\n" + tr("preview_note")
        if not t["info"]["dynamic"]:
            note += "\n" + tr("static_note")
        self.preview_note.configure(text=note)

    def set_state(self, t, key):
        t["state"] = key
        for iid, tt in self.iids.items():
            if tt is t:
                self.tree.item(iid, values=self.row_values(t))

    def open_last(self):
        if self.last_folder and os.path.isdir(self.last_folder):
            os.startfile(self.last_folder)

    # ------------------------------------------------------------------ conversion
    def convert(self):
        if self.busy or self.finished:   # "Done": the same themes are not converted again until another theme is loaded
            return
        if not self.check_firmware():
            messagebox.showwarning(APP_TITLE, tr("need_fw"))
            return
        jobs = [t for t in self.themes if t["info"]["dynamic"]]
        if not jobs:
            messagebox.showinfo(APP_TITLE, tr("need_theme"))
            return
        mode = self.dest_mode.get()
        target = self.we_dir if mode == "we" else self.folder_var.get().strip()
        if not target:
            messagebox.showwarning(APP_TITLE, tr("need_folder"))
            return
        self.persist()
        self.busy = True
        self.convert_btn.state(["disabled"])
        self.progress.configure(maximum=len(jobs), value=0)
        threading.Thread(target=self.worker, args=(jobs, mode, target, self.fw_var.get().strip()), daemon=True).start()

    def worker(self, jobs, mode, target, fw):
        q = self.q
        BUILD_STEPS = 6   # messages build() emits: read, scene, textures, shaders, geometry, done
        for i, t in enumerate(jobs):
            name = t["info"]["name"]
            q.put(("state", t, "st_converting"))
            q.put(("progress", i + 0.02))
            seen = [0]

            def build_log(m, i=i):
                seen[0] += 1
                q.put(("log", m))
                q.put(("progress", i + 0.7 * min(1.0, seen[0] / BUILD_STEPS)))
            try:
                tmp = tempfile.mkdtemp(prefix="ps3theme_")
                out = os.path.join(tmp, inst.folder_name(name))
                build(t["path"], out, None, fw, log=build_log)
                q.put(("log", tr("log_preview")))
                q.put(("progress", i + 0.75))
                inst.make_preview(out, log=lambda m: q.put(("log", m)))
                q.put(("progress", i + 0.9))
                os.makedirs(target, exist_ok=True)
                final = inst.install(out, target, inst.folder_name(name))
                q.put(("log", tr("log_saved", path=final)))
                q.put(("done", t, final, mode))
            except ConvertError as e:
                q.put(("log", tr("log_error", name=name, err=e)))
                q.put(("state", t, "st_error"))
            except Exception as e:  # any unexpected failure is shown and does not bring the window down
                q.put(("log", tr("log_unexpected", name=name, err=repr(e))))
                q.put(("state", t, "st_error"))
            q.put(("progress", i + 1.0))
        q.put(("finished", mode))

    def poll(self):
        try:
            while True:
                item = self.q.get_nowait()
                kind = item[0]
                if kind == "log":
                    self.log(item[1])
                elif kind == "state":
                    self.set_state(item[1], item[2])
                elif kind == "done":
                    self.set_state(item[1], "st_installed" if item[3] == "we" else "st_saved")
                    self.last_folder = os.path.dirname(item[2])
                    self.open_btn.state(["!disabled"])
                elif kind == "progress":
                    # set the value directly: step() wraps to 0 at the maximum, so the bar would never show as full
                    self.progress_value = item[1]
                    self.progress.configure(value=item[1])
                elif kind == "finished":
                    self.busy = False
                    self.finished = True
                    self.convert_btn.state(["!disabled"])
                    self.convert_btn.configure(text=tr("done_btn"))
                    self.progress_value = float(self.progress["maximum"])
                    self.progress.configure(value=self.progress_value)
                    self.log(tr("done_we") if item[1] == "we" else tr("done_folder"))
        except queue.Empty:
            pass
        self.after(100, self.poll)


def cli(argv):
    """Windowless mode: PS3toWallpaperEngine --convert theme.p3t [--out folder | --install] [--firmware dev_flash]
    [--lang xx] [--log file]. Returns 0 when everything succeeds."""
    import argparse
    ap = argparse.ArgumentParser(prog="PS3toWallpaperEngine --convert")
    ap.add_argument("p3t", nargs="+")
    ap.add_argument("--out", help="output folder (default: install into Wallpaper Engine)")
    ap.add_argument("--firmware", default="")
    ap.add_argument("--lang", default="")
    ap.add_argument("--log", default="")
    ap.add_argument("--no-preview", action="store_true")
    a = ap.parse_args(argv)
    i18n.set_language(a.lang or load_settings().get("lang") or i18n.detect_language())
    logf = open(a.log, "w", encoding="utf-8") if a.log else None

    def log(m):
        if logf:
            logf.write(m + "\n"); logf.flush()
        try:
            print(m)
        except (OSError, UnicodeEncodeError, AttributeError):
            pass

    fw = a.firmware or load_settings().get("firmware") or inst.find_firmware()
    target = a.out or inst.find_wallpaper_engine_projects()
    if not target:
        log(tr("we_missing"))
        return 2
    rc = 0
    for p in a.p3t:
        name = os.path.splitext(os.path.basename(p))[0]
        try:
            info = theme_info(p)
            name = info["name"]
            tmp = tempfile.mkdtemp(prefix="ps3theme_")
            out = os.path.join(tmp, inst.folder_name(name))
            build(p, out, None, fw, log=log)
            if not a.no_preview:
                log(tr("log_preview"))
                inst.make_preview(out, log=log)
            os.makedirs(target, exist_ok=True)
            log(tr("log_saved", path=inst.install(out, target, inst.folder_name(name))))
        except ConvertError as e:
            log(tr("log_error", name=name, err=e)); rc = 1
        except Exception as e:
            log(tr("log_unexpected", name=name, err=repr(e))); rc = 1
    if logf:
        logf.close()
    return rc


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--convert":
        sys.exit(cli(sys.argv[2:]))
    App().mainloop()
