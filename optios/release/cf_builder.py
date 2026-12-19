#!/usr/bin/env python3
"""Dedicated trusted builder only. Stage, record inputs or seal one private Cuttlefish dist; no VM."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import zipfile
import zlib

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import gate as g
sys.path.insert(0, str(HERE.parents[1]))
from emulator.cuttlefish import preflight as cf

DEVICE = "vsoc_x86_64_only"
CF_DIR = "device/optimulator/optios_cf"
CF_FILES = ("AndroidProducts.mk", "optios_cf_x86_64.mk")
CROSS = ("boot.img", "init_boot.img", "vendor_boot.img", "vbmeta.img", "vbmeta_system.img",
         "vbmeta_system_dlkm.img", "vbmeta_vendor_dlkm.img")
EVIDENCE = "org.optimulator.optios.cf-builder-evidence/1"


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def cf_files():
    return {n: g.record_file(g.regular(g.ROOT / "cuttlefish", n))["sha256"] for n in CF_FILES}


def check_layer(top):
    dest = top / CF_DIR
    want = cf_files()
    g.require(dest.is_dir() and not dest.is_symlink() and g.dir_inventory(dest) == set(want),
              "Cuttlefish stage missing or contains unexpected files")
    for n, digest in want.items():
        g.require(g.record_file(g.regular(top, CF_DIR + "/" + n))["sha256"] == digest,
                  "staged Cuttlefish source differs: " + n)
    return want


def stage(top, apply=False):
    top = g.aosp_layer.preflight(top, g.LOCK)
    cf_git = top / "device/google/cuttlefish"
    g.require(g.project_commit(cf_git) == cf.CVD_REV, "wrong or dirty Cuttlefish checkout")
    g.regular(top, "device/google/cuttlefish/vsoc_x86_64_only/phone/aosp_cf.mk")
    shared = top / "device/optimulator/optios"
    dest = top / CF_DIR
    want = cf_files()
    g.require(not (top / "device").is_symlink() and not shared.parent.is_symlink()
              and not shared.is_symlink() and not dest.is_symlink(), "linked staging path")
    if dest.exists():
        check_layer(top)
    if shared.exists():
        g.source_tree(top)
    else:
        g.aosp_layer.stage(top, g.ROOT, g.LOCK, apply=apply)
    if apply and not dest.exists():
        # mkdir without exist_ok; never replace an existing product. Discovery file last.
        dest.mkdir()
        for n in sorted(want, key=lambda n: n == "AndroidProducts.mk"):
            with g.regular(g.ROOT / "cuttlefish", n).open("rb") as src, (dest / n).open("xb") as out:
                shutil.copyfileobj(src, out)
    if apply:
        check_layer(top)
        g.source_tree(top)
    return {"applied": apply, "shared": str(shared), "cuttlefish": str(dest), "files": want}


def source(top):
    layer = check_layer(top)
    record = g.source_record(top, cuttlefish_layer=True)
    g.require(record["projects"].get("device/google/cuttlefish") == cf.CVD_REV, "wrong Cuttlefish revision")
    return {"schema": "org.optimulator.optios.cf-source/1", "product": cf.PRODUCT,
            "tag": cf.TAG, "aosp_and_shared_layer": record, "cuttlefish_layer": layer}


def selected(archive, name, limit):
    items = [i for i in archive.infolist() if i.orig_filename == name]
    g.require(len(items) == 1, "expected exactly one target member: " + name)
    info = items[0]
    g.require(0 < info.file_size <= limit and not (info.flag_bits & 1)
              and stat.S_IFMT(info.external_attr >> 16) in (0, stat.S_IFREG)
              and info.compress_type in (zipfile.ZIP_DEFLATED, zipfile.ZIP_STORED),
              "unexpected file type/size: " + name)
    return info


def small_member(archive, name, limit):
    with archive.open(selected(archive, name, limit)) as fp:
        data = fp.read(limit + 1)
        g.require(len(data) <= limit and not fp.read(1), "metadata too large: " + name)
        return data


def hashed(fp, maximum):
    h = hashlib.sha256()
    n = 0
    while True:
        chunk = fp.read(g.CHUNK)
        if not chunk:
            break
        n += len(chunk)
        g.require(n <= maximum, "size limit exceeded")
        h.update(chunk)
    g.require(n > 0, "empty input")
    return {"sha256": h.hexdigest(), "bytes": n}


def stat_artifact(path, maximum):
    g.require(0 < path.stat().st_size <= maximum, "unexpected artifact size: " + path.name)
    with path.open("rb") as f:
        return {"name": path.name, **hashed(f, maximum)}


def identity(raw, build_id):
    values = {}
    for line in raw.decode("utf8").splitlines():
        if line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        g.require(key not in values or values[key] == val, "conflicting property: " + key)
        values[key] = val
    for name, val in {"ro.product.product.name": cf.PRODUCT, "ro.product.product.device": DEVICE,
                      "ro.product.product.brand": "OptiOS", "ro.product.product.manufacturer": "Optimulator",
                      "ro.product.build.version.sdk": "35", "ro.product.build.type": "userdebug",
                      "ro.product.build.version.incremental": build_id}.items():
        g.require(values.get(name) == val, "target files product identity mismatch: " + name)
    fp = values.get("ro.product.build.fingerprint", "")
    g.require(re.fullmatch(r"OptiOS/" + cf.PRODUCT + "/" + DEVICE + r":15/[A-Za-z0-9._-]+/"
                           + re.escape(build_id) + r":userdebug/[a-zA-Z0-9._,-]+", fp),
              "unexpected product fingerprint")
    return fp


def publish_new(path, raw):
    # Publish complete bytes, never replacing a receipt from another build or run.
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".cf-record-") as fp:
        fp.write(raw)
        fp.flush()
        os.fsync(fp.fileno())
        os.link(fp.name, path)


def reference_super(work):
    # platform/build r36 core/Makefile: INTERNAL_SUPERIMAGE_DIST_TARGET.
    # Do NOT use PRODUCT_OUT/super.img (development build from installed images).
    return g.regular(work, f"out/target/product/{DEVICE}/obj/PACKAGING/super.img_intermediates/super.img")


def verify_outputs(dist, build_id, manifest_raw, aapt2, dist_super):
    """Dist of a single newly built, trusted OUT_DIR; never accepts downloaded archives for repackaging."""
    dist = Path(dist).resolve(strict=True)
    g.require(cf.matches(cf.BUILD_ID, build_id), "invalid build number")
    src_digest = sha(manifest_raw)
    image = g.regular(dist, f"{cf.PRODUCT}-img-{build_id}.zip")
    host = g.regular(dist, "cvd-host_package.tar.gz")
    tf = g.regular(dist, f"{cf.PRODUCT}-target_files-{build_id}.zip")
    receipt_path, evidence_path = dist / "receipt.json", dist / "builder-evidence.json"
    g.require(not any(os.path.lexists(p) for p in (receipt_path, evidence_path)),
              "receipt or evidence already exists; refusing to replace")
    art = stat_artifact(image, 32 * cf.GIB)
    host_art = stat_artifact(host, 8 * cf.GIB)
    tf_art = stat_artifact(tf, 64 * cf.GIB)
    with host.open("rb") as f:
        cf.check_host_header(f)
    with image.open("rb") as f:
        cf.scan_images(f, art["bytes"])
    # Target-files of the *same* private builder output, not untrusted transport inputs:
    # no archive paths are extracted; only the selected APK goes to a private temp file.
    with zipfile.ZipFile(image) as iz, zipfile.ZipFile(tf) as tz:
        g.require(len(tz.infolist()) < 400000, "target-files has too many members")
        prop = small_member(tz, "PRODUCT/etc/build.prop", 2 * g.CHUNK)
        fp = identity(prop, build_id)
        home = small_member(tz, "PRODUCT/etc/preferred-apps/optios-home.xml", g.CHUNK)
        g.require(home == g.small(g.regular(g.ROOT, "config/optios-home.xml")), "wrong preferred HOME XML")
        apk = small_member(tz, "PRODUCT/app/OptiLauncher/OptiLauncher.apk", 16 * g.CHUNK)
        with tempfile.TemporaryDirectory(dir=dist, prefix=".cf-apk-") as tmp:
            tool = g.trusted_tool(aapt2)
            apk_path = Path(tmp) / "OptiLauncher.apk"
            apk_path.write_bytes(apk)
            output = subprocess.run([tool, "dump", "badging", str(apk_path)], check=True,
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
            g.check_launcher_badging(output.stdout.decode("utf8"))
        # Close the gap where a stale/wrong super is added to an otherwise correct ZIP.
        # This is byte identity with this build's selected output, not a filesystem inspection.
        g.require(0 < dist_super.stat().st_size <= 64 * cf.GIB, "target-files reference super size")
        with dist_super.open("rb") as f:
            built_super = hashed(f, 64 * cf.GIB)
        with iz.open(selected(iz, "super.img", 64 * cf.GIB)) as f:
            g.require(hashed(f, 64 * cf.GIB) == built_super, "flash super differs from target-files reference")
        paired = {}
        for n in CROSS:
            def part(z, member):
                with z.open(selected(z, member, cf.GIB)) as f:
                    return hashed(f, cf.GIB)
            common = part(iz, n)
            g.require(common == part(tz, "IMAGES/" + n), "image/target-files byte mismatch: " + n)
            paired[n] = common
    receipt = {"schema": 1, "product": cf.PRODUCT, "tag": cf.TAG, "cuttlefish_commit": cf.CVD_REV,
               "abi": "x86_64", "variant": "userdebug",
               "provenance": {"origin": "optios_builder", "build_id": build_id,
                              "input_manifest_sha256": src_digest}, "image_zip": art, "host_tar": host_art}
    raw = g.canonical(receipt)
    evidence = {"schema": EVIDENCE, "receipt_sha256": sha(raw), "build_id": build_id,
                "product_fingerprint": fp, "source_manifest_sha256": src_digest,
                "target_files": tf_art, "same_partition_bytes": paired, "target_files_reference_super": built_super,
                "target_files_product_prop_sha256": sha(prop), "optios_home_xml_sha256": sha(home),
                "launcher_apk_sha256": sha(apk), "scope": "trusted-build-target-files-and-matched-partitions",
                "super_contents_independently_verified": False, "boot_verified": False}
    eraw = g.canonical(evidence)
    publish_new(evidence_path, eraw)
    publish_new(receipt_path, raw)
    return {"receipt": str(receipt_path), "receipt_sha256": sha(raw), "evidence_sha256": sha(eraw),
            "product_fingerprint": fp, "boot_verified": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    s = sub.add_parser("stage")
    s.add_argument("tree", type=Path)
    s.add_argument("--apply", action="store_true")
    sub.add_parser("source").add_argument("tree", type=Path)
    out = sub.add_parser("seal", help="only same-build private dist from build-cf.sh")
    for name in ("tree", "dist", "prior_source", "aapt2"):
        out.add_argument(name, type=Path)
    out.add_argument("build_id")
    try:
        args = parser.parse_args()
        top = args.tree.resolve(strict=True)
        if args.action == "stage":
            report = stage(top, args.apply)
        elif args.action == "source":
            report = source(top)
        else:
            now = g.canonical(source(top))
            g.require(g.small(args.prior_source) == now, "source changed during build")
            want_number = "optios.cf." + sha(now)[:16]
            g.require(args.build_id == want_number, "build number does not identify the pre-build manifest")
            work = args.prior_source.parent.resolve(strict=True)
            g.require(args.prior_source.name == "pre-build-source.json" and
                      args.dist.resolve(strict=True) == work / "out/dist", "dist must belong to this fresh work area")
            expected_tool = work / "out/host/linux-x86/bin/aapt2"
            g.require(args.aapt2.resolve(strict=True) == expected_tool.resolve(strict=True),
                      "expected this build's host aapt2")
            report = verify_outputs(args.dist, args.build_id, now, args.aapt2, reference_super(work))
        sys.stdout.buffer.write(g.canonical(report))
        return 0
    except (OSError, EOFError, ValueError, UnicodeError, zipfile.BadZipFile, tarfile.TarError,
            subprocess.SubprocessError, zlib.error, NotImplementedError) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
