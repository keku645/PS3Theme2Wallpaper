"""Finding Wallpaper Engine and the firmware, rendering the preview with a headless browser, and installing the wallpaper."""
import os
import re
import shutil
import subprocess
import tempfile

from .i18n import tr

FIRMWARE_CANDIDATES = [
    os.path.join(os.environ.get("APPDATA", ""), "rpcs3", "dev_flash"),
    r"C:\RPCS3\dev_flash",
    r"C:\Program Files\RPCS3\dev_flash",
]
BROWSERS = [
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
]


def firmware_ok(dev_flash):
    return bool(dev_flash) and os.path.isfile(os.path.join(dev_flash, "vsh", "resource", "qgl", "raf.qrc"))


def _rpcs3_candidates():
    """Usual RPCS3 dev_flash locations on every drive (portable installs in common folders)."""
    yield from FIRMWARE_CANDIDATES
    home = os.path.expanduser("~")
    for base in (os.path.join(home, "Desktop"), os.path.join(home, "Downloads"), os.path.join(home, "Documents")):
        for name in ("RPCS3", "rpcs3"):
            yield os.path.join(base, name, "dev_flash")
    drives = [d + ":\\" for d in "CDEFGHIJKLMNOPQRSTUVWXYZ" if os.path.exists(d + ":\\")]
    for drv in drives:
        for rel in ("RPCS3", "rpcs3", r"Emulators\RPCS3", r"Emulators\PS3\RPCS3", r"Emuladores\RPCS3",
                    r"Games\RPCS3", r"Juegos\RPCS3", r"Program Files\RPCS3", r"PS3\RPCS3"):
            yield os.path.join(drv, rel, "dev_flash")
        # one level below the root: X:\<folder>\rpcs3*\dev_flash
        try:
            for top in os.listdir(drv):
                tp = os.path.join(drv, top)
                if not os.path.isdir(tp) or top.startswith(("$", "System Volume")):
                    continue
                if top.lower().startswith("rpcs3"):
                    yield os.path.join(tp, "dev_flash")
        except OSError:
            continue


def find_firmware():
    for c in _rpcs3_candidates():
        if firmware_ok(c):
            return c
    return ""


def _steam_libraries():
    libs = []
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as k:
            steam = winreg.QueryValueEx(k, "SteamPath")[0]
        libs.append(os.path.normpath(steam))
        vdf = os.path.join(steam, "steamapps", "libraryfolders.vdf")
        if os.path.isfile(vdf):
            for m in re.finditer(r'"path"\s+"([^"]+)"', open(vdf, encoding="utf-8", errors="replace").read()):
                libs.append(os.path.normpath(m.group(1).replace("\\\\", "\\")))
    except OSError:
        pass
    libs.append(r"C:\Program Files (x86)\Steam")
    seen, out = set(), []
    for l in libs:
        if l.lower() not in seen:
            seen.add(l.lower())
            out.append(l)
    return out


def find_wallpaper_engine_projects():
    """Wallpaper Engine's projects\\myprojects folder, or '' if it is not installed."""
    for lib in _steam_libraries():
        we = os.path.join(lib, "steamapps", "common", "wallpaper_engine")
        if os.path.isdir(we):
            return os.path.join(we, "projects", "myprojects")
    return ""


def find_browser():
    for b in BROWSERS:
        if os.path.isfile(b):
            return b
    return ""


def make_preview(out_dir, seconds=3.0, log=print):
    """Renders the converted wallpaper at 'seconds' seconds with a headless browser and saves preview.jpg."""
    browser = find_browser()
    if not browser:
        log(tr("warn_no_browser"))
        return False
    from PIL import Image
    url = "file:///" + os.path.abspath(os.path.join(out_dir, "index.html")).replace("\\", "/").replace(" ", "%20")
    detail = ""
    # headless Edge sometimes exits without writing the screenshot (machine load, first run of the profile):
    # retry with a larger budget and, if it still fails, report the exit code and its last error.
    for attempt, budget in enumerate((8000, 12000, 20000), 1):
        prof = tempfile.mkdtemp(prefix="ps3theme_prev_")
        shot = os.path.join(prof, "shot.png")
        args = [browser, "--headless=new", "--user-data-dir=" + prof, "--allow-file-access-from-files",
                "--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist",
                "--no-first-run", "--no-default-browser-check", "--window-size=1920,1080", "--hide-scrollbars",
                "--virtual-time-budget=%d" % budget, "--screenshot=" + shot, url + "?t=%g&shot=1" % seconds]
        try:
            r = subprocess.run(args, timeout=120, capture_output=True,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if os.path.isfile(shot) and os.path.getsize(shot) > 0:
                Image.open(shot).convert("RGB").resize((640, 360), Image.LANCZOS).save(
                    os.path.join(out_dir, "preview.jpg"), quality=90)
                return True
            errs = [l for l in r.stderr.decode("utf-8", "replace").splitlines() if "ERROR" in l or "FATAL" in l]
            detail = "rc=%s%s" % (r.returncode, (" · " + errs[-1].split("] ", 1)[-1][:160]) if errs else "")
        except (OSError, subprocess.SubprocessError) as e:
            detail = str(e)
        finally:
            shutil.rmtree(prof, ignore_errors=True)
    log(tr("warn_preview_fail", err=detail))
    return False


def folder_name(title):
    slug = re.sub(r"[^a-z0-9]+", "_", title.lower()).strip("_") or "theme"
    return "ps3_" + slug[:48]


def install(out_dir, projects_dir, name):
    """Copies the wallpaper into Wallpaper Engine (projects\\myprojects\\<name>) and returns the final path."""
    def ours(path):
        pj = os.path.join(path, "project.json")
        try:
            return "ps3theme2wallpaper" in open(pj, encoding="utf-8").read()
        except OSError:
            return False

    dst = os.path.join(projects_dir, name)
    n = 2
    while os.path.exists(dst) and not ours(dst):   # never delete a folder this tool did not create
        dst = os.path.join(projects_dir, "%s_%d" % (name, n))
        n += 1
    if os.path.isdir(dst):
        shutil.rmtree(dst)
    shutil.copytree(out_dir, dst)
    return dst
