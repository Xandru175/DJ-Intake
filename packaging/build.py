"""Builds the one file a friend downloads: DJ-Intake-Windows.exe or DJ-Intake-Mac.dmg, for the system it runs on.

    python packaging/build.py

Needs requirements.txt and packaging/requirements.txt installed, and on Windows Inno Setup 6. The release
workflow (.github/workflows/release.yml) runs it on both systems. The file lands in packaging/out.

The app is unsigned, so both systems warn the first time it opens; the download page shows the way past.
"""

import os
import platform
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import urllib.request
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
WORK, OUT = HERE / "work", HERE / "out"
MAC = sys.platform == "darwin"
NAME = "DJ Intake"
VERSION = re.search(r'VERSION = "([^"]+)"', (ROOT / "dj_intake" / "__init__.py").read_text(encoding="utf-8")).group(1)

FPCALC = "https://github.com/acoustid/chromaprint/releases/download/v1.5.1/chromaprint-fpcalc-1.5.1-"
SLSKD = "https://github.com/slskd/slskd/releases/download/0.26.0/slskd-0.26.0-"
BEAT_MODEL = "https://cloud.cp.jku.at/public.php/dav/files/7ik4RrBKTS273gp/final0.ckpt"
# parts of the source that only run from source: the controller bridge, training and the release itself
NOT_PACKED = shutil.ignore_patterns("__pycache__", "controller.py", "tune", "release.py", "music_sync.py")
# what an update may import later without a new runtime: everything Python comes with, but its window toolkit and tests
NO_STDLIB = {"tkinter", "turtle", "turtledemo", "idlelib", "test", "antigravity", "this", "ensurepip", "venv", "lib2to3"}


def fetch(url: str, target: Path) -> Path:
    target.parent.mkdir(parents=True, exist_ok=True)
    if not target.exists():
        print("Fetching", url, flush=True)
        part = target.with_suffix(".part")
        with urllib.request.urlopen(url, timeout=120) as response, part.open("wb") as out:
            shutil.copyfileobj(response, out)
        part.rename(target)
    return target


def tools() -> Path:
    """fpcalc, slskd and the beat model, as the app expects them."""
    folder, fetched = WORK / "tools", WORK / "fetched"
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    kind = ("macos-universal.tar.gz" if MAC else "windows-x86_64.zip")
    unpacked = fetched / "fpcalc"
    archive = fetch(FPCALC + kind, fetched / kind)
    shutil.rmtree(unpacked, ignore_errors=True)
    if MAC:
        with tarfile.open(archive) as tar:
            tar.extractall(unpacked, filter="data")
    else:
        with zipfile.ZipFile(archive) as z:
            z.extractall(unpacked)
    program = "fpcalc" if MAC else "fpcalc.exe"
    shutil.copy2(next(unpacked.rglob(program)), folder / program)
    kind = f"osx-{'arm64' if platform.machine() == 'arm64' else 'x64'}.zip" if MAC else "win-x64.zip"
    with zipfile.ZipFile(fetch(SLSKD + kind, fetched / kind)) as z:
        z.extractall(folder / "slskd")
    fetch(BEAT_MODEL, fetched / "beat.ckpt")
    shutil.copy2(fetched / "beat.ckpt", folder / "beat_this-final0.ckpt")
    if MAC:
        for path in (folder / "fpcalc", folder / "slskd" / "slskd"):
            path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
            sign(path)
    return folder


def sign(path: Path) -> None:
    """A signature that names nobody: a Mac will not run a program without at least that."""
    subprocess.run(["codesign", "--force", "--sign", "-", str(path)], check=True)


def program() -> Path:
    """The app itself: PyInstaller packs Python and the packages, then dj_intake and the tools go in beside them."""
    import PyInstaller.__main__
    from PyInstaller.utils.hooks import collect_submodules

    sys.path.insert(0, str(ROOT))
    ours = [m for m in collect_submodules("dj_intake")
            if not m.startswith(("dj_intake.tune", "dj_intake.controller", "dj_intake.release", "dj_intake.music_sync"))]
    stdlib = [m for m in sys.stdlib_module_names if m not in NO_STDLIB and not m.startswith("_")]
    (WORK / "app.spec").write_text(SPEC.format(
        launch=str(HERE / "launch.py"), root=str(ROOT), hidden=ours + stdlib, exclude=["tkinter", "test"],
        icon=str(HERE / ("icon.icns" if MAC else "icon.ico")), name=NAME, version=VERSION, mac=MAC), encoding="utf-8")
    PyInstaller.__main__.run([str(WORK / "app.spec"), "--noconfirm", "--distpath", str(WORK / "dist"),
                              "--workpath", str(WORK / "pyinstaller")])
    built = WORK / "dist" / (f"{NAME}.app" if MAC else NAME)
    home = built / "Contents" / "Resources" / "app" if MAC else built / "app"
    shutil.rmtree(home, ignore_errors=True)
    shutil.copytree(ROOT / "dj_intake", home / "dj_intake", ignore=NOT_PACKED)
    shutil.copytree(tools(), home / "tools", symlinks=True)
    if MAC:
        subprocess.run(["codesign", "--force", "--deep", "--sign", "-", str(built)], check=True)
        subprocess.run(["codesign", "--verify", "--deep", "--strict", str(built)], check=True)
    return built


# dj_intake is traced for what it imports, then left out of the packed modules, so launch.py can pick which copy runs
SPEC = """
from PyInstaller.utils.hooks import collect_all
datas, binaries, hidden = [], [], {hidden!r}
for package in ("beat_this", "pyrekordbox", "rotary_embedding_torch", "sqlcipher3", "soundfile", "webview"):
    d, b, h = collect_all(package)
    datas += d; binaries += b; hidden += h
a = Analysis([{launch!r}], pathex=[{root!r}], datas=datas, binaries=binaries, hiddenimports=hidden, excludes={exclude!r})
a.pure = [entry for entry in a.pure if entry[0].split(".")[0] != "dj_intake"]
exe = EXE(PYZ(a.pure), a.scripts, exclude_binaries=True, name={name!r}, icon={icon!r}, console=False, upx=False)
files = COLLECT(exe, a.binaries, a.datas, name={name!r}, upx=False)
if {mac!r}:
    BUNDLE(files, name={name!r} + ".app", icon={icon!r}, bundle_identifier="io.github.xandru175.dj-intake",
           version={version!r}, info_plist={{"NSHighResolutionCapable": True, "LSMinimumSystemVersion": "12.0",
                                            "NSAppTransportSecurity": {{"NSAllowsLocalNetworking": True}}}})
"""


def installer(built: Path) -> Path:
    compiler = shutil.which("iscc") or next(
        (str(p) for base in (os.environ.get("ProgramFiles(x86)", ""), os.environ.get("ProgramFiles", ""),
                             os.environ.get("LOCALAPPDATA", "") + "/Programs")
         for p in [Path(base) / "Inno Setup 6" / "ISCC.exe"] if p.exists()), None)
    if not compiler:
        sys.exit("Inno Setup 6 is needed: choco install innosetup")
    subprocess.run([compiler, "/Qp", f"/DVersion={VERSION}", f"/DBuilt={built}", f"/O{OUT}", str(HERE / "windows.iss")],
                   check=True)
    return OUT / "DJ-Intake-Windows.exe"


def disk_image(built: Path) -> Path:
    import dmgbuild

    target = OUT / "DJ-Intake-Mac.dmg"
    target.unlink(missing_ok=True)
    dmgbuild.build_dmg(str(target), NAME, settings={
        "files": [str(built)], "symlinks": {"Applications": "/Applications"}, "format": "UDZO",
        "icon": str(HERE / "icon.icns"), "background": str(HERE / "mac-window.png"), "icon_size": 112, "text_size": 13,
        "window_rect": ((200, 160), (640, 560)), "default_view": "icon-view",
        "icon_locations": {f"{NAME}.app": (170, 150), "Applications": (470, 150)}})
    return target


def main() -> None:
    WORK.mkdir(exist_ok=True)
    OUT.mkdir(exist_ok=True)
    built = program()
    made = disk_image(built) if MAC else installer(built)
    print(f"{made}: {made.stat().st_size / 1e6:.0f} MB")


if __name__ == "__main__":
    main()
