"""Small invented archives / local fixture Git only; not Android images."""
import hashlib
import io
import json
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile
import unittest
from unittest import mock
import zipfile

import cf_builder as b
import test_gate as gt


class Source(unittest.TestCase):
    def setUp(self):
        # Reuse the synthetic golden checkout, add a real local fixture Cuttlefish Git
        # project and pin its commit in the fixture manifest (never download a ref).
        self.fx = gt.GateTest()
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)
        self.top = self.fx.top
        self.cd = self.top / "device/google/cuttlefish"
        gt.write(self.cd / "vsoc_x86_64_only/phone/aosp_cf.mk", b"# synthetic fixture\n")
        pin = mock.patch.object(b.cf, "CVD_REV", gt.gitrepo(self.cd))
        pin.start()
        self.addCleanup(pin.stop)
        mf = self.top / ".repo/manifests"
        manifest = (mf / "default.xml").read_bytes().replace(
            b"</manifest>", b'<project name="device/google/cuttlefish"/></manifest>')
        gt.write(mf / "default.xml", manifest)
        shutil.rmtree(mf / ".git")  # temp fixture repo only, reinitialize its local test tag.
        b.g.LOCK["manifest"].update(commit=gt.gitrepo(mf), sha256=b.sha(manifest))
        self.dest = self.top / b.CF_DIR

    def test_real_private_staging_both_layers_and_record(self):
        shutil.rmtree(self.fx.layer)
        self.assertFalse(b.stage(self.top)["applied"])
        self.assertFalse(self.dest.exists())
        self.assertFalse(self.fx.layer.exists())
        self.assertTrue(b.stage(self.top, True)["applied"])
        self.assertEqual(set(b.check_layer(self.top)), set(b.CF_FILES))
        self.assertTrue(b.stage(self.top, True)["applied"])  # exact existing stage, no writes
        source = b.source(self.top)
        self.assertEqual(source["aosp_and_shared_layer"]["projects"]["device/google/cuttlefish"], b.cf.CVD_REV)
        # Goldfish gate continues to reject CF beside its own product.
        with self.assertRaisesRegex(ValueError, "foreign"):
            b.g.source_record(self.top)

    def test_foreign_or_dirty_layer_not_admitted(self):
        b.stage(self.top, True)
        (self.dest / b.CF_FILES[0]).write_text("# stale\n")
        with self.assertRaisesRegex(ValueError, "differs"):
            b.stage(self.top, True)
        self.assertEqual((self.dest / b.CF_FILES[0]).read_text(), "# stale\n")
        with self.assertRaisesRegex(ValueError, "differs"):
            b.source(self.top)

    def test_foreign_checkout_dirty_or_wrong_pin_not_staged(self):
        (self.cd / "foreign").write_text("dirty")
        with self.assertRaisesRegex(ValueError, "modified"):
            b.stage(self.top, True)
        self.assertFalse(self.dest.exists())


class Receipt(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=b.HERE, prefix=".cf-fixture-")
        self.addCleanup(tmp.cleanup)
        self.d = Path(tmp.name)
        self.number = "optios.cf.fixture"
        self.pin = b'{"fixture":true}\n'
        self.img = self.d / f"{b.cf.PRODUCT}-img-{self.number}.zip"
        self.tf = self.d / f"{b.cf.PRODUCT}-target_files-{self.number}.zip"
        self.fingerprint = f"OptiOS/{b.cf.PRODUCT}/{b.DEVICE}:15/TEST/{self.number}:userdebug/test-keys"
        prop = {"ro.product.product.name": b.cf.PRODUCT, "ro.product.product.device": b.DEVICE,
                "ro.product.product.brand": "OptiOS", "ro.product.product.manufacturer": "Optimulator",
                "ro.product.build.version.sdk": "35", "ro.product.build.type": "userdebug",
                "ro.product.build.version.incremental": self.number, "ro.product.build.fingerprint": self.fingerprint}
        self.p = "PRODUCT/etc/build.prop"
        self.target = {self.p: "".join(f"{k}={v}\n" for k,v in prop.items()).encode(),
                       "PRODUCT/app/OptiLauncher/OptiLauncher.apk": b"synthetic fixture only",
                       "PRODUCT/etc/preferred-apps/optios-home.xml": (b.g.ROOT / "config/optios-home.xml").read_bytes()}
        self.images = {n: ("fixture-" + n).encode() for n in b.cf.REQUIRED}
        self.images["android-info.txt"] = b"config=phone\n"
        self.super_img = self.d / "super.img"
        self.super_img.write_bytes(self.images["super.img"])
        self.target.update({"IMAGES/"+n: self.images[n] for n in b.CROSS})
        with tarfile.open(self.d/"cvd-host_package.tar.gz", "w:gz") as t:
            p = tarfile.TarInfo("./bin/launch_cvd"); p.size = 4
            t.addfile(p, io.BytesIO(b"fake"))
        # We are testing recipe / parsing and not real AOSP host tools or a real APK here.
        self.badging = subprocess.CompletedProcess([], 0,
            b"package: name='org.optimulator.optios' versionCode='3' versionName='0.3.0'\n"
            b"application-label:'Opti Launcher'\n"
            b"launchable-activity: name='org.optimulator.optios.HomeActivity'\n", b"")

    def seal(self):
        for path, data in ((self.img, self.images), (self.tf, self.target)):
            with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
                for n, content in data.items():
                    z.writestr(n, content)
        with mock.patch.object(b.g, "trusted_tool", return_value="/trusted-fixture/aapt2"), \
             mock.patch.object(b.subprocess, "run", return_value=self.badging):
            return b.verify_outputs(self.d, self.number, self.pin, "fixture-aapt2", self.super_img)

    def test_seal_interoperates_with_engine_receipt_and_pins_evidence(self):
        report = self.seal()
        confirm = b.cf.candidate(self.d/"receipt.json", report["receipt_sha256"], False)
        self.assertEqual(confirm["build_id"], self.number)
        self.assertTrue(confirm["artifact_hashes_match"])
        raw = (self.d/"builder-evidence.json").read_bytes()
        evidence = json.loads(raw)
        self.assertEqual(evidence["receipt_sha256"], report["receipt_sha256"])
        self.assertEqual(b.sha(raw), report["evidence_sha256"])
        self.assertEqual(evidence["product_fingerprint"], self.fingerprint)
        self.assertEqual(set(evidence["same_partition_bytes"]), set(b.CROSS))
        self.assertFalse(evidence["boot_verified"])
        self.assertFalse(evidence["super_contents_independently_verified"])
        with self.assertRaisesRegex(ValueError, "already exists"):
            self.seal()

    def test_selects_target_files_super_not_development_image(self):
        product = self.d / "out" / "target" / "product" / b.DEVICE
        gt.write(product / "super.img", b"unrelated development super")
        with self.assertRaises((ValueError, FileNotFoundError)):
            b.reference_super(self.d)
        path = product / "obj/PACKAGING/super.img_intermediates/super.img"
        gt.write(path, self.images["super.img"])
        self.assertEqual(b.reference_super(self.d), path)
        self.super_img = path
        self.seal()
        proof = json.loads((self.d / "builder-evidence.json").read_bytes())
        self.assertEqual(proof["target_files_reference_super"]["sha256"], b.sha(self.images["super.img"]))

    def test_mixed_target_files_rejected(self):
        self.target["IMAGES/vbmeta_system.img"] = b"another build"
        with self.assertRaisesRegex(ValueError, "byte mismatch"):
            self.seal()
        self.assertFalse((self.d/"receipt.json").exists())

    def test_replaced_flash_super_without_touching_boot_is_rejected(self):
        self.images["super.img"] = b"foreign"
        with self.assertRaisesRegex(ValueError, "flash super"):
            self.seal()
        self.assertFalse((self.d/"receipt.json").exists())

    def test_stale_sdk_product_rejected(self):
        self.target[self.p] = self.target[self.p].replace(b.cf.PRODUCT.encode(), b"optios_x86_64")
        with self.assertRaisesRegex(ValueError, "product identity"):
            self.seal()

    def test_wrong_build_number_rejected(self):
        self.target[self.p] = self.target[self.p].replace(self.number.encode(), b"stock")
        with self.assertRaisesRegex(ValueError, "incremental"):
            self.seal()

    def test_optihome_or_wrong_preference_rejected(self):
        self.badging.stdout = self.badging.stdout.replace(b"Opti Launcher", b"OptiHome")
        with self.assertRaisesRegex(ValueError, "wrong launcher"):
            self.seal()
        self.target["PRODUCT/etc/preferred-apps/optios-home.xml"] = b"other"
        with self.assertRaisesRegex(ValueError, "wrong preferred"):
            self.seal()

    def test_missing_host_artifact_no_receipt(self):
        (self.d/"cvd-host_package.tar.gz").unlink()
        with self.assertRaises(FileNotFoundError):
            self.seal()
        self.assertFalse((self.d/"receipt.json").exists())
