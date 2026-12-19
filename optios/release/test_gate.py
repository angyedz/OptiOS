"""Synthetic fixtures only. No AOSP download, emulator, mounts, existing images or system writes."""
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import unittest
from unittest import mock
import zipfile
import zlib

import gate as g

HERE = Path(__file__).resolve().parent
TAG = "android-15.0.0_r36"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def gitrepo(root):
    base = ["git", "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
            "-c", "commit.gpgSign=false", "-c", "tag.gpgSign=false", "-c", "core.hooksPath=/dev/null",
            "-C", str(root)]
    for cmd in (["init", "-q"], ["add", "."], ["commit", "-qm", "test"], ["tag", TAG]):
        subprocess.run(base + cmd, check=True, capture_output=True)
    return subprocess.check_output(base + ["rev-parse", "HEAD"]).decode().strip()


def disk(ordered):
    """Minimal primary GPT for the parser's unit tests, with synthetic partition bytes."""
    n = 4
    first = start = 6
    table = bytearray(n * 128)
    payload = bytearray()
    for i, (name, data) in enumerate(ordered):
        size = (len(data) + 511) // 512
        entry = i * 128
        table[entry:entry+16] = bytes([i + 1]) * 16
        table[entry+16:entry+32] = bytes([i + 3]) * 16
        struct.pack_into("<QQ", table, entry+32, start, start + size - 1)
        encoded = name.encode("utf-16-le")
        table[entry+56:entry+56+len(encoded)] = encoded
        start += size
        payload.extend(data.ljust(size * 512, b"\0"))
    head = bytearray(512)
    head[:8] = b"EFI PART"
    struct.pack_into("<III", head, 8, 0x10000, 92, 0)
    struct.pack_into("<QQQQ", head, 24, 1, start + 1, first, start - 1)
    struct.pack_into("<QIII", head, 72, 2, n, 128, zlib.crc32(table))
    struct.pack_into("<I", head, 16, zlib.crc32(head[:92]))
    return bytes(512) + bytes(head) + bytes(table) + bytes((first - 3) * 512) + bytes(payload) + bytes(1024)


def notice_fixture():
    return gzip.compress(b'<licenses><file-name contentId="sample">/sample</file-name>'
                         b'<file-content contentId="sample"><![CDATA[Fixture only]]></file-content></licenses>', mtime=0)


def product_files():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("AndroidManifest.xml", b"fixture, not an Android binary")
        z.writestr("classes.dex", b"dex\nfixture, not executable")
    fp = "OptiOS/optios_x86_64/emu64x:15/fixture/1:userdebug/test-keys"
    return {"product-build.prop": (
        "ro.product.product.name=optios_x86_64\nro.product.product.device=emu64x\n"
        "ro.product.product.brand=OptiOS\nro.product.product.manufacturer=Optimulator\n"
        "ro.product.build.version.sdk=35\nro.product.build.type=userdebug\n"
        "ro.product.build.fingerprint=" + fp + "\n").encode(),
        "vendor-build.prop": (
        "ro.product.vendor.name=optios_x86_64\nro.product.vendor.device=emu64x\n"
        "ro.vendor.build.version.sdk=35\nro.vendor.build.type=userdebug\n"
        "ro.vendor.build.fingerprint=" + fp + "\n").encode(),
        "optios-home.xml": (g.ROOT / "config/optios-home.xml").read_bytes(),
        "OptiLauncher.apk": buf.getvalue(), **{name: notice_fixture() for name in g.NOTICE_FILES}}


class GateTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix=".release-fixture-", dir=HERE)
        self.addCleanup(self.temp.cleanup)
        self.t = Path(self.temp.name)
        self.top = self.t / "android"
        manifest = b'<manifest><default revision="refs/tags/android-15.0.0_r36"/><project name="platform/build" path="build/make"><linkfile src="envsetup.sh" dest="build/envsetup.sh"/></project><project name="platform/build/soong" path="build/soong"/><project name="device/generic/goldfish"/><project name="darwin" groups="notdefault,platform-darwin"/></manifest>'
        mf = self.top / ".repo/manifests"
        make = self.top / "build/make"
        gold = self.top / "device/generic/goldfish"
        write(mf / "default.xml", manifest)
        write(self.top / ".repo/manifest.xml", b'<manifest><include name="default.xml"/></manifest>')
        write(make / "envsetup.sh", b"pinned-build\n")
        write(self.top / "build/soong/soong_ui.bash", b"fixture\n")
        gitrepo(self.top / "build/soong")
        (self.top / "build/envsetup.sh").symlink_to("make/envsetup.sh")
        write(gold / "board.mk", b"goldfish\n")
        write(self.top / g.PACKAGE_RULE, b"fixture rules\n")
        lock = {"tag": TAG, "api": 35, "manifest": {"sha256": sha(manifest), "commit": gitrepo(mf)},
                "build": {"project": "platform/build", "commit": gitrepo(make), "path": "build/make/envsetup.sh",
                          "sha256": sha(b"pinned-build\n")},
                "goldfish": {"project": "device/generic/goldfish", "commit": gitrepo(gold),
                             "files": {"board.mk": sha(b"goldfish\n")}}}
        overrides = mock.patch.multiple(g, LOCK=lock, RULE_SHA=sha(b"fixture rules\n"))
        overrides.start()
        self.addCleanup(overrides.stop)
        self.layer = self.top / "device/optimulator/optios"
        for p in g.aosp_layer.payload(g.ROOT):
            write(self.layer / p, (g.ROOT / p).read_bytes())
        self.out = self.t / "fresh-out/target/product/emu64x"
        self.prod = product_files()
        self.sysprop = (b"ro.product.cpu.abi=x86_64\nro.build.type=userdebug\nro.build.version.sdk=35\n")
        self.bundle = self.t / "candidate"
        self.scratch = self.t / "scratch"
        self.scratch.mkdir()
        self.before = self.t / "before.json"

    def make_out(self, super_data=b"synthetic-super", vendor_data=b"fake-vendor"):
        values = {k: b"fixture-" + k.encode() for k in g.INPUTS}
        values.update({"system.img": disk([("vbmeta", b"fake-vbmeta"), ("super", super_data)]),
                       "vendor.img": disk([("vendor", vendor_data)]),
                       "kernel-ranchu": bytes(0x202) + b"HdrS", "ramdisk.img": b"070701fixture",
                       "build.prop": self.sysprop})
        for name, origin in g.INPUTS.items():
            write(self.out / origin, values[name])

    def record(self):
        write(self.before, g.canonical(g.source_record(self.top)))

    def fake_extract(self):
        extract = self.t / "extracted"
        for name, data in self.prod.items():
            write(extract / name, data)
        return mock.patch.object(g, "from_image", return_value=g.contextlib.nullcontext(extract))

    def packed(self):
        self.record()
        self.make_out()
        with self.fake_extract():
            return g.pack(self.top, self.out, self.before, self.bundle, "userdebug", self.scratch, ())

    def rewrite_receipt(self):
        path = self.bundle / "manifest.json"
        m = g.json_file(path)
        m["files"] = g.inventory(self.bundle)
        write(path, g.canonical(m))

    def test_preflight_has_no_side_effects_and_uses_decimal_disk(self):
        scratch = self.t / "empty"
        scratch.mkdir()
        with mock.patch.object(g.os, "sysconf", side_effect=lambda n: {"SC_PHYS_PAGES": 4_000_000,
                                                                      "SC_PAGE_SIZE": 4096}[n]), \
             mock.patch.object(g.shutil, "disk_usage", return_value=type("D", (), {"free": 420_000_000_000})()):
            result = g.host_state(scratch, False)
        self.assertFalse(result["ready"])
        self.assertTrue(result["checks"]["freeDisk"])
        self.assertFalse(result["checks"]["physicalRam64GB"])
        self.assertEqual(list(scratch.iterdir()), [])

    def test_all_git_revisions_and_local_changes_checked(self):
        src = g.source_record(self.top)
        self.assertEqual(len(src["projects"]), 3)
        (self.top / "build/make/untracked-goes-into-build").write_bytes(b"bad")
        with self.assertRaisesRegex(ValueError, "modified/untracked"):
            g.source_record(self.top)

    def test_untracked_overlay_outside_repo_paths_or_wrong_active_manifest_refused(self):
        overlay = self.top / "device/another-vendor/AndroidProducts.mk"
        write(overlay, b"fixture not permitted to enter build")
        with self.assertRaisesRegex(ValueError, "outside the recorded projects"):
            g.source_record(self.top)
        overlay.unlink()
        overlay.parent.rmdir()
        write(self.top / ".repo/manifest.xml", b'<manifest><include name="alternate.xml"/></manifest>')
        with self.assertRaisesRegex(ValueError, "active Repo manifest"):
            g.source_record(self.top)

    def test_ignored_build_input_also_refused(self):
        make = self.top / "build/make"
        write(make / ".git/info/exclude", b"hidden-override.mk\n")
        write(make / "hidden-override.mk", b"ignored by git, not necessarily by Soong")
        with self.assertRaisesRegex(ValueError, "modified/untracked"):
            g.source_record(self.top)

    def test_notice_is_not_merely_a_file_with_the_right_name(self):
        self.packed()
        for bad in (
                b"not-gzip",
                gzip.compress(b"<licenses/>"),
                gzip.compress(b'<licenses><file-name contentId="unknown">a</file-name></licenses>'),
                gzip.compress(b'<!DOCTYPE licenses><licenses/>'),
                notice_fixture()[:-3]):
            write(self.bundle/"evidence/product-NOTICE.xml.gz", bad)
            self.rewrite_receipt()
            with self.assertRaisesRegex(ValueError, "NOTICE"):
                g.verify(self.bundle)

    def test_old_shared_package_or_wrong_launcher_permissions_refused(self):
        lines = ("package: name='org.optimulator.optios' versionCode='3' versionName='0.3.0'\n"
                 "application-label:'Opti Launcher'\n"
                 "launchable-activity: name='org.optimulator.optios.HomeActivity'\n")
        g.check_launcher_badging(lines)
        for bad in (lines.replace("Opti Launcher","OptiHome"), lines.replace("versionCode='3'","versionCode='1'"),
                    lines + "uses-permission: name='android.permission.INTERNET'\n"):
            with self.assertRaisesRegex(ValueError, "wrong launcher"):
                g.check_launcher_badging(bad)

    def test_stage_and_partner_are_not_interchangeable(self):
        stray = self.layer / "unexpected.mk"
        stray.write_text("test")
        with self.assertRaisesRegex(ValueError, "file set"):
            g.source_tree(self.top)
        stray.unlink()
        write(self.top / "vendor/optimulator/partner/gms.mk", b"fixture")
        with self.assertRaisesRegex(ValueError, "Vanilla rejects"):
            g.source_tree(self.top)

    def test_modified_pinned_rule_fails(self):
        (self.top / g.PACKAGE_RULE).write_text("different")
        with self.assertRaisesRegex(ValueError, "packaging rule"):
            g.source_tree(self.top)

    def test_contract_refuses_wrong_source_revision(self):
        src = g.source_record(self.top)
        src["projects"]["build/make"] = "0" * 40
        with self.assertRaisesRegex(ValueError, "core revisions"):
            g.verify_source(src, (self.top / ".repo/manifests/default.xml").read_bytes())

    def test_pack_then_verify_digest(self):
        result = self.packed()
        self.assertFalse(result["bootVerified"])
        self.assertFalse(result["signedProvenance"])
        self.assertEqual(result["scope"], "artifact-integrity-only")
        self.assertEqual(result, g.verify(self.bundle, result["manifestSha256"]))
        self.assertEqual((self.out / "system-qemu.img").read_bytes(), (self.bundle / "sysdir/system.img").read_bytes())
        with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
            g.verify(self.bundle, "0" * 64)

    def test_pack_only_into_new_directory(self):
        self.record()
        self.make_out()
        self.bundle.mkdir()
        with self.assertRaises(FileExistsError):
            g.pack(self.top, self.out, self.before, self.bundle, "userdebug", self.scratch, ())
        self.assertFalse(list(self.bundle.iterdir()))

    def test_input_not_partition_image_or_link(self):
        self.record()
        self.make_out()
        (self.out / "system-qemu.img").unlink()
        write(self.out / "system.img", b"raw-partition-not-qemu")
        (self.out / "system-qemu.img").symlink_to("system.img")
        with self.assertRaisesRegex(ValueError, "symlink refused"):
            g.pack(self.top, self.out, self.before, self.bundle, "userdebug", self.scratch, ())
        self.assertFalse(self.bundle.exists())

    def test_rejects_tampering_extra_files_and_symlinks(self):
        self.packed()
        extra = self.bundle / "sysdir/extra"
        extra.write_bytes(b"unexpected")
        with self.assertRaisesRegex(ValueError, "unexpected/missing"):
            g.verify(self.bundle)
        extra.unlink()
        kernel = self.bundle / "sysdir/kernel-ranchu"
        kernel.write_bytes(b"other")
        with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
            g.verify(self.bundle)
        kernel.unlink()
        kernel.symlink_to(self.out / "kernel-ranchu")
        with self.assertRaisesRegex(ValueError, "symlink refused"):
            g.verify(self.bundle)

    def test_no_stock_candidate_even_with_new_hashes(self):
        self.packed()
        side = self.bundle / "evidence/product-build.prop"
        side.write_bytes(side.read_bytes().replace(b"optios_x86_64", b"sdk_google_phone_x86_64"))
        self.rewrite_receipt()
        with self.assertRaisesRegex(ValueError, "product partition identity"):
            g.verify(self.bundle)

    def test_rejects_relabelled_variant(self):
        self.packed()
        path = self.bundle / "manifest.json"
        manifest = g.json_file(path)
        manifest["identity"]["variant"] = "user"
        write(path, g.canonical(manifest))
        with self.assertRaisesRegex(ValueError, "product partition identity"):
            g.verify(self.bundle)

    def test_invalid_primary_gpt_and_wrong_partition_layout(self):
        self.packed()
        image = self.bundle / "sysdir/system.img"
        good = image.read_bytes()
        bad = bytearray(good)
        bad[528] ^= 0x80  # primary-header CRC
        image.write_bytes(bad)
        with self.assertRaisesRegex(ValueError, "GPT CRC"):
            g.gpt(image)
        image.write_bytes(disk([("system", b"no dynamic super")]))
        self.rewrite_receipt()
        with self.assertRaisesRegex(ValueError, "vbmeta"):
            g.verify(self.bundle)

    def test_arbitrary_envsetup_link_refused(self):
        entry = self.top / "build/envsetup.sh"
        entry.unlink()
        wrong = self.t / "another-script"
        wrong.write_text("not the pinned env")
        entry.symlink_to(wrong)
        with self.assertRaisesRegex(ValueError, "pinned build entry point"):
            g.source_tree(self.top)

    def test_prebuild_receipt_must_match_after_build(self):
        self.record()
        self.make_out()
        doc = g.json_file(self.before)
        doc["layer"]["optios_x86_64.mk"] = "2" * 64
        write(self.before, g.canonical(doc))
        with self.assertRaisesRegex(ValueError, "source changed"):
            g.pack(self.top, self.out, self.before, self.bundle, "userdebug", self.scratch, ())
        self.assertFalse(self.bundle.exists())

    def test_destination_cannot_be_a_subdirectory_of_source_or_product(self):
        self.record()
        self.make_out()
        for unsafe in (self.top / "candidate", self.out / "candidate"):
            with self.assertRaisesRegex(ValueError, "outside source checkout"):
                g.pack(self.top, self.out, self.before, unsafe, "userdebug", self.scratch, ())
            self.assertFalse(unsafe.exists())

    def test_foreign_vendor_or_extra_directory_is_rejected(self):
        self.packed()
        invalid = self.bundle / "sysdir/overrides"
        invalid.mkdir()
        with self.assertRaisesRegex(ValueError, "unexpected bundle subdirectory"):
            g.verify(self.bundle)
        invalid.rmdir()
        side = self.bundle / "evidence/vendor-build.prop"
        side.write_bytes(side.read_bytes().replace(b"optios_x86_64", b"sdk_phone64_x86_64"))
        self.rewrite_receipt()
        with self.assertRaisesRegex(ValueError, "vendor partition identity"):
            g.verify(self.bundle)

    @unittest.skipUnless(shutil.which("mke2fs") and shutil.which("debugfs"), "requires host ext4 tools")
    def test_gpt_slice_real_ext4_extraction_with_fixture_lpunpack_and_aapt(self):
        # This is NOT a real liblp super image or real bootable APK. Only debugfs/ext4 are real.
        rootfs = self.t / "rootfs"
        for name, guest_path in g.MEMBERS.items():
            write(rootfs / guest_path.lstrip("/"), self.prod[name])
        write(rootfs / "etc/NOTICE.xml.gz", notice_fixture())
        write(rootfs / "system/etc/NOTICE.xml.gz", notice_fixture())
        write(rootfs / "build.prop", self.prod["vendor-build.prop"])
        write(rootfs / "system/build.prop", self.sysprop)
        image = self.t / "synthetic-product.ext4"
        with image.open("xb") as f:
            f.truncate(4 * g.CHUNK)
        subprocess.run([shutil.which("mke2fs"), "-q", "-F", "-t", "ext4", "-d", str(rootfs), str(image)],
                       check=True, capture_output=True)
        self.make_out(image.read_bytes(), image.read_bytes())
        self.record()
        lp, aapt = self.t / "fixture-lpunpack", self.t / "fixture-aapt"
        lp.write_text("#!/bin/sh\n[ \"$*\" = '-p product -p system -p vendor super.img .' ] || exit 3\n"
                      "for x in product system vendor; do cp super.img \"$x.img\" || exit 1; done\n")
        aapt.write_text("#!/bin/sh\n[ \"$*\" = 'dump badging OptiLauncher.apk' ] || exit 3\n"
                        "printf \"%s\\n\" \"package: name='org.optimulator.optios' versionCode='3' versionName='0.3.0'\" "
                        "\"application-label:'Opti Launcher'\" "
                        "\"launchable-activity: name='org.optimulator.optios.HomeActivity'\"\n")
        lp.chmod(0o700)
        aapt.chmod(0o700)
        tools = (lp, Path(shutil.which("debugfs")), aapt)
        got = g.pack(self.top, self.out, self.before, self.bundle, "userdebug", self.scratch, tools)
        self.assertFalse(got["bootVerified"])
        self.assertEqual((self.bundle / "evidence/OptiLauncher.apk").read_bytes(), self.prod["OptiLauncher.apk"])
        opts = ["inspect", str(self.bundle), "--scratch", str(self.scratch),
                "--lpunpack", str(lp), "--debugfs", str(tools[1]), "--aapt2", str(aapt)]
        with g.contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(g.main(opts), 0)
        # Re-hash a syntactically valid forged APK sidecar; byte-for-byte re-extraction must still fail.
        with zipfile.ZipFile(self.bundle / "evidence/OptiLauncher.apk", "a") as z:
            z.writestr("not-in-real-partition", b"data")
        self.rewrite_receipt()
        with self.assertRaisesRegex(ValueError, "differs from true product partition"):
            g.main(opts)
        self.assertEqual(list(self.scratch.iterdir()), [])
