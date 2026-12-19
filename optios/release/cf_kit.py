#!/usr/bin/env python3
"""Pack this exact reviewable CF source subset; NO SDK/host packages, keys, or flashable image."""
import argparse
import io
import json
import os
from pathlib import Path
import sys
import tarfile
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import cf_builder as b

TOP = HERE.parents[1]
PREFIX = "OptiOS-cuttlefish-builder"
EXTRA = (
    "optios/upstream.lock.json", "optios/tools/aosp_layer.py",
    "optios/cuttlefish/AndroidProducts.mk", "optios/cuttlefish/optios_cf_x86_64.mk",
    "optios/cuttlefish/README.md", "optios/release/CUTTLEFISH.md", "optios/release/cf_builder.py",
    "optios/release/cf_kit.py", "optios/release/build-cf.sh", "optios/release/gate.py",
    "optios/release/test_gate.py", "optios/release/test_cf_builder.py",
    "emulator/cuttlefish/__init__.py", "emulator/cuttlefish/preflight.py",
)
EXEC = "optios/release/build-cf.sh"
LIMIT = 4 * 1024**2


def collect():
    files = {}
    for rel in [*("optios/" + p.as_posix() for p in b.g.aosp_layer.payload(b.g.ROOT)), *EXTRA]:
        b.g.require(rel not in files, "duplicate kit source: " + rel)
        files[rel] = b.g.small(b.g.regular(TOP, rel), 1024**2)
    files["KIT.json"] = b.g.canonical({
        "schema": "org.optimulator.optios.cf-source-kit/1", "product": b.cf.PRODUCT, "tag": b.cf.TAG,
        "has_system_image": False, "has_host_package": False, "public_redistribution_cleared": False,
        "sources": {name: {"sha256": b.sha(data), "bytes": len(data)} for name,data in sorted(files.items())}})
    return files


def make(files):
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:", format=tarfile.USTAR_FORMAT) as archive:
        for name,data in sorted(files.items()):
            i = tarfile.TarInfo(PREFIX + "/" + name)
            i.size, i.mode = len(data), 0o755 if name == EXEC else 0o644
            i.mtime = i.uid = i.gid = 0
            i.uname = i.gname = ""
            archive.addfile(i, io.BytesIO(data))
    raw = out.getvalue()
    b.g.require(len(raw) <= LIMIT, "oversize kit")
    return raw


def entry():
    cli = argparse.ArgumentParser(description=__doc__)
    sub = cli.add_subparsers(dest="action", required=True)
    for act in ("pack", "verify", "check-tree"):
        child = sub.add_parser(act)
        if act != "check-tree":
            child.add_argument("archive", type=Path)
        if act != "pack":
            child.add_argument("--expect-sha256", required=True)
    args = cli.parse_args()
    try:
        files = collect()
        raw = make(files)
        h = b.sha(raw)
        if args.action == "pack":
            b.publish_new(args.archive, raw)  # full private file, publish without replacement
        else:
            b.g.require(args.expect_sha256 == h, "trusted archive digest does not match these sources")
            if args.action == "verify":
                path = args.archive.absolute()
                archive = b.g.regular(path.parent, path.name)
                b.g.require(b.g.small(archive, LIMIT) == raw, "archive differs from expected bytes")
            else:
                allowed_dirs = {p.as_posix() for n in files for p in Path(n).parents}
                b.g.require(b.g.dir_inventory(TOP) == set(files), "unexpected unpacked file set")
                for path in TOP.rglob("*"):
                    rel = path.relative_to(TOP).as_posix()
                    if path.is_dir():
                        b.g.require(rel in allowed_dirs, "foreign directory: " + rel)
                    else:
                        b.g.require(b.g.small(path, 1024**2) == files[rel], "wrong contents: " + rel)
                        b.g.require(bool(path.stat().st_mode & 0o111) == (rel == EXEC),
                                    "wrong executable status: " + rel)
        print(json.dumps({"product": b.cf.PRODUCT, "sha256": h, "files": len(files), "bytes": len(raw),
                          "system_image": False, "host_package": False, "boot_verified": False}))
        return 0
    except (OSError, ValueError, tarfile.TarError) as err:
        print(f"refused: {err}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(entry())
