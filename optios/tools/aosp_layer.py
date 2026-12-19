"""Stage only the product source into the matching AOSP checkout; never use adb or flash."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile

ROOT = Path(__file__).resolve().parent.parent

def checksums(lock):
    yield lock["build"]["path"], lock["build"]["sha256"]
    for path, digest in lock["goldfish"]["files"].items():
        yield "device/generic/goldfish/" + path, digest

def preflight(top, lock):
    top = Path(top).resolve(strict=True)
    if not (top / "build/envsetup.sh").is_file() or not (top / "build/soong/soong_ui.bash").is_file():
        raise ValueError("not a populated AOSP checkout: build/envsetup.sh or build/soong missing")
    for path, expected in checksums(lock):
        candidate = top / path
        if not candidate.is_file() or hashlib.sha256(candidate.read_bytes()).hexdigest() != expected:
            raise ValueError(f"{path}: absent or different from {lock['tag']}; refusing to stage")
    return top

# Filenames are a closed review list. Never export an APK, a host key or an editor backup
# just because it happened to be placed below launcher/src or res.
PRODUCT_FILES = tuple(sorted((
    "Android.bp", "AndroidProducts.mk", "optios_x86_64.mk", "optios_partner_x86_64.mk",
    "config/optios-home.xml", "launcher/Android.bp", "launcher/AndroidManifest.xml",
    "launcher/src/org/optimulator/optios/Catalog.java", "launcher/src/org/optimulator/optios/HomeActivity.java",
    "launcher/res/drawable/opti_mark.xml", "launcher/res/values/strings.xml",
    "launcher/res/values/styles.xml", "launcher/res/values-ru/strings.xml",
)))

def payload(source):
    top = Path(source).resolve(strict=True)
    for name in PRODUCT_FILES:
        p = top
        for part in Path(name).parts:
            p = p / part
            if p.is_symlink():
                raise ValueError("linked product input refused: " + name)
        if not p.is_file():
            raise ValueError("missing reviewed product file: " + name)
    for folder in ("launcher/src", "launcher/res"):
        for p in (top / folder).rglob("*"):
            name = p.relative_to(top).as_posix()
            if p.is_symlink() or (not p.is_dir() and name not in PRODUCT_FILES):
                raise ValueError("unreviewed launcher source/resource; not staging: " + name)
    yield from map(Path, PRODUCT_FILES)

def stage(top, source, lock, apply=False):
    top = preflight(top, lock)
    source = Path(source).resolve(strict=True)
    names = list(payload(source))
    parent = top/"device/optimulator"
    if (top/"device").is_symlink() or parent.is_symlink():
        raise ValueError("destination directory is a symlink")
    dest = parent/"optios"
    if dest.exists() or dest.is_symlink():
        raise ValueError("destination already exists; refusing to replace " + str(dest))
    if not apply:
        return dest, len(names)
    parent.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".opti-stage-", dir=parent) as tmp:
        tmp_dest = Path(tmp)/"source"; tmp_dest.mkdir()
        for name in names:
            (tmp_dest/name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source/name, tmp_dest/name)
        # mkdir is exclusive: never overwrite even an empty directory someone created mid-stage.
        dest.mkdir()
        # Prevent partially staged product from being discovered: publish AndroidProducts.mk last.
        for child in sorted(tmp_dest.iterdir(), key=lambda p: p.name == "AndroidProducts.mk"):
            os.rename(child, dest/child.name)
    return dest, len(names)

def load_lock():
    return json.loads((ROOT/"upstream.lock.json").read_text())
