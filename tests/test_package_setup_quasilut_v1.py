"""V1 Setup+Quasi-LUT SD card package hard gate: clean pass and tamper fail.

Every negative case runs the real CLI (`tools/verify_v1_package_gate.py`) and
requires a non-zero exit. No camera, no card writes, no firmware execution.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

CARD_IMAGE = "DCOLYMP/E1089999.BIN"
RECOVERY_IMAGE = "RECOVERY/E1089999.BIN.recovery"
CORE_IMAGE = "EP5MODS/CORE.BIN"
LIST_TXT = "EP5MODS/LIST.TXT"
QLUT_WARM = "EP5LUT/Q0000001.QLT"
QLUT_SILVER = "EP5LUT/Q0000002.QLT"
FIRST_READ = "先读.txt"
READ_ME = "READ-ME.txt"
STOCK_SHA256 = "cc59a4e13b3bf6c46405bd396975cb9c93a7634b7a4a36822259b1fc498b5cfd"


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def find_stock() -> Path | None:
    env = os.environ.get("EP5_STOCK")
    candidates = [Path(env)] if env else []
    candidates += [
        ROOT / "data/ep5-stock/OLY_E_108_1800_0000_0000.BIN",
        ROOT.parent / "ep5-w21-neutralize/data/ep5-stock/OLY_E_108_1800_0000_0000.BIN",
    ]
    for path in candidates:
        try:
            if path.is_file() and path.stat().st_size == 44826624 and sha(
                    path.read_bytes()) == STOCK_SHA256:
                return path
        except OSError:
            continue
    return None


def find_build() -> Path | None:
    env = os.environ.get("EP5_V1_BUILD")
    candidates = [Path(env)] if env else []
    candidates += [
        ROOT / "build/v1/native-core",
        ROOT / "build/ticket07b",
        ROOT.parent / "ep5-ticket07b-hotswap/build/ticket07b",
    ]
    for path in candidates:
        if ((path / "core/CORE.BIN").is_file()
                and (path / "core/manifest.json").is_file()
                and (path / "stage1/MAIN.overlay.bin").is_file()
                and (path / "stage1/manifest.json").is_file()):
            return path
    return None


def find_existing_package() -> Path | None:
    env = os.environ.get("EP5_V1_PACKAGE")
    candidates = [Path(env)] if env else []
    candidates += [
        ROOT / "build/v1/package-fixture",
        Path("/d/0_Project/01Test/ep5-fw-reverse/build/deliverables/ep5-setup-quasilut-v1"),
    ]
    for path in candidates:
        card = path / "card-root"
        if (card / "manifest.json").is_file() and (card / "SHA256SUMS").is_file():
            return card
    return None


def run_gate(card_root: Path, build: Path | None = None):
    command = [sys.executable, "-X", "utf8",
               str(ROOT / "tools/verify_v1_package_gate.py"),
               "--package", str(card_root.parent),
               "--card-root", str(card_root)]
    if build is not None:
        command += ["--build-dir", str(build)]
    return subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=300)


class TmpCard:
    """A hardlinked copy of the clean card-root; mutated files break their link."""

    def __init__(self, source: Path, root: Path):
        self.root = root
        self.card = root / "card-root"
        shutil.copytree(source, self.card, copy_function=os.link)

    @property
    def manifest_path(self):
        return self.card / "manifest.json"

    def read_manifest(self):
        return json.loads(self.manifest_path.read_text(encoding="utf-8"))

    def write_file(self, relative: str, data: bytes):
        path = self.card / relative
        if path.exists():
            path.unlink()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def write_manifest(self, manifest: dict):
        path = self.manifest_path
        if path.exists():
            path.unlink()
        path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
                        encoding="utf-8")

    def resign(self):
        """Recompute manifest.files and SHA256SUMS for all payload files.

        Used by negative cases that must fail a structural check even when the
        checksum bookkeeping is self-consistent.
        """
        manifest = self.read_manifest()
        files, sizes = {}, {}
        for path in sorted(self.card.rglob("*")):
            if not path.is_file():
                continue
            relative = path.relative_to(self.card).as_posix()
            if relative in ("manifest.json", "SHA256SUMS"):
                continue
            data = path.read_bytes()
            files[relative] = sha(data)
            sizes[relative] = len(data)
        manifest["files"] = files
        self.write_manifest(manifest)
        sums = "".join(f"{files[name]}  {name}\n" for name in sorted(files))
        self.write_file("SHA256SUMS", sums.encode("utf-8"))


class PackageSetupQuasiLutV1Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from tools import package_setup_quasilut_v1 as packager
        stock = find_stock()
        build = find_build()
        existing = find_existing_package()
        cls.temp = tempfile.TemporaryDirectory()
        cls.temp_root = Path(cls.temp.name)
        cls.build = build
        if existing is not None:
            cls.clean_card = existing
            cls.packaged = False
        elif stock is not None and build is not None:
            cls.fixture = cls.temp_root / "fixture"
            packager.build_package(cls.fixture, build_dir=build, stock_path=stock,
                                   make_zip=True)
            cls.clean_card = cls.fixture / "card-root"
            cls.packaged = True
        else:
            raise unittest.SkipTest(
                "V1 clean package fixture or stock image/build artifacts are unavailable; "
                f"stock={stock}, build={build}, existing={existing}")

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def setUp(self):
        self._dirs = []

    def tearDown(self):
        for directory in self._dirs:
            shutil.rmtree(directory, ignore_errors=True)

    def tampered(self, name: str) -> TmpCard:
        directory = Path(tempfile.mkdtemp(dir=self.temp_root, prefix=name))
        self._dirs.append(directory)
        return TmpCard(self.clean_card, directory)

    def assert_gate_fails(self, card_root: Path, build: Path | None = None):
        result = run_gate(card_root, build)
        self.assertNotEqual(
            result.returncode, 0,
            msg=f"gate unexpectedly accepted tampered package:\n{result.stdout}\n{result.stderr}")
        payload = json.loads(result.stdout)
        self.assertFalse(payload["ok"])

    def test_clean_package_passes_gate_cli_and_reports_emu_verified(self):
        result = run_gate(self.clean_card, self.build)
        self.assertEqual(result.returncode, 0, result.stdout + "\n" + result.stderr)
        report = json.loads(result.stdout)
        self.assertTrue(report["ok"])
        self.assertEqual(report["evidence_level"], "emu-verified")
        self.assertIs(report["installable"], False)
        self.assertIs(report["camera_ready"], False)
        self.assertIs(report["physical_camera_test"], False)
        self.assertEqual(report["blocks_changed"], ["MAIN", "LANGUAGE01"])
        self.assertIs(report["checksum_valid"], True)
        self.assertEqual(report["sha256sums_entries"], 8)
        manifest = json.loads((self.clean_card / "manifest.json").read_text(encoding="utf-8"))
        self.assertIs(manifest["installable"], False)
        self.assertIs(manifest["camera_ready"], False)
        self.assertIs(manifest["physical_camera_test"], False)
        self.assertEqual(manifest["evidence_level"], "emu-verified")

    def test_clean_package_importable_gate_api(self):
        from tools.verify_v1_package_gate import V1PackageGateError, verify_package
        report = verify_package(self.clean_card, build_dir=self.build)
        self.assertTrue(report["ok"])
        self.assertIsInstance(V1PackageGateError, type)

    def test_tampered_manifest_safety_flags_fail(self):
        for flag in ("installable", "camera_ready", "physical_camera_test"):
            with self.subTest(flag=flag):
                tmp = self.tampered(f"flag-{flag}")
                manifest = tmp.read_manifest()
                manifest[flag] = True
                tmp.write_manifest(manifest)
                self.assert_gate_fails(tmp.card)

    def test_tampered_manifest_evidence_level_fails(self):
        tmp = self.tampered("evidence")
        manifest = tmp.read_manifest()
        manifest["evidence_level"] = "camera-verified"
        tmp.write_manifest(manifest)
        self.assert_gate_fails(tmp.card)

    def test_flipped_container_byte_fails(self):
        tmp = self.tampered("flip-bin")
        data = bytearray((tmp.card / CARD_IMAGE).read_bytes())
        data[1024] ^= 1
        tmp.write_file(CARD_IMAGE, bytes(data))
        self.assert_gate_fails(tmp.card)

    def test_flipped_container_byte_with_rehashed_manifest_still_fails_oe_checksum(self):
        tmp = self.tampered("flip-bin-resign")
        data = bytearray((tmp.card / CARD_IMAGE).read_bytes())
        data[len(data) // 2] ^= 1
        tmp.write_file(CARD_IMAGE, bytes(data))
        tmp.resign()
        self.assert_gate_fails(tmp.card)

    def test_flipped_qlut_byte_fails(self):
        tmp = self.tampered("flip-qlut")
        data = bytearray((tmp.card / QLUT_WARM).read_bytes())
        data[0x100] ^= 1
        tmp.write_file(QLUT_WARM, bytes(data))
        self.assert_gate_fails(tmp.card)

    def test_flipped_qlut_byte_with_rehashed_manifest_still_fails_crc(self):
        tmp = self.tampered("flip-qlut-resign")
        data = bytearray((tmp.card / QLUT_WARM).read_bytes())
        data[0x100] ^= 1
        tmp.write_file(QLUT_WARM, bytes(data))
        tmp.resign()
        self.assert_gate_fails(tmp.card)

    def test_flipped_core_byte_fails(self):
        tmp = self.tampered("flip-core")
        data = bytearray((tmp.card / CORE_IMAGE).read_bytes())
        data[70] ^= 1
        tmp.write_file(CORE_IMAGE, bytes(data))
        self.assert_gate_fails(tmp.card)

    def test_flipped_core_byte_with_rehashed_manifest_still_fails_core_validate(self):
        tmp = self.tampered("flip-core-resign")
        data = bytearray((tmp.card / CORE_IMAGE).read_bytes())
        data[70] ^= 1
        tmp.write_file(CORE_IMAGE, bytes(data))
        tmp.resign()
        self.assert_gate_fails(tmp.card)

    def test_flipped_recovery_byte_fails(self):
        tmp = self.tampered("flip-recovery")
        data = bytearray((tmp.card / RECOVERY_IMAGE).read_bytes())
        data[2048] ^= 1
        tmp.write_file(RECOVERY_IMAGE, bytes(data))
        self.assert_gate_fails(tmp.card)

    def test_recovery_with_core_bin_fails(self):
        tmp = self.tampered("recovery-core")
        tmp.write_file("RECOVERY/CORE.BIN", b"not a core")
        tmp.resign()
        self.assert_gate_fails(tmp.card)

    def test_recovery_with_list_txt_fails(self):
        tmp = self.tampered("recovery-list")
        tmp.write_file("RECOVERY/LIST.TXT", b"MONO.E5P\r\n")
        tmp.resign()
        self.assert_gate_fails(tmp.card)

    def test_recovery_with_ep5lut_directory_or_zip_fails(self):
        tmp = self.tampered("recovery-lut")
        tmp.write_file("RECOVERY/EP5LUT/Q0000001.QLT", (tmp.card / QLUT_WARM).read_bytes())
        tmp.resign()
        self.assert_gate_fails(tmp.card)

        tmp = self.tampered("recovery-zip")
        tmp.write_file("RECOVERY/archive.zip", b"PK\x03\x04not a real zip")
        tmp.resign()
        self.assert_gate_fails(tmp.card)

    def test_first_read_wrong_sha_fails(self):
        tmp = self.tampered("doc-sha")
        text = (tmp.card / FIRST_READ).read_text(encoding="utf-8")
        manifest = tmp.read_manifest()
        real = manifest["images"]["installer"]["sha256"]
        tmp.write_file(FIRST_READ, text.replace(real, "0" * 64).encode("utf-8"))
        tmp.resign()
        self.assert_gate_fails(tmp.card)

    def test_read_me_wrong_recovery_sha_fails(self):
        tmp = self.tampered("doc-rec-sha")
        text = (tmp.card / READ_ME).read_text(encoding="utf-8")
        real = STOCK_SHA256
        tmp.write_file(READ_ME, text.replace(real, "f" * 64).encode("utf-8"))
        tmp.resign()
        self.assert_gate_fails(tmp.card)

    def test_doc_missing_camera_ready_false_fails(self):
        tmp = self.tampered("doc-flag")
        text = (tmp.card / FIRST_READ).read_text(encoding="utf-8")
        tmp.write_file(FIRST_READ, text.replace("camera_ready=false", "").encode("utf-8"))
        tmp.resign()
        self.assert_gate_fails(tmp.card)

    def test_doc_banned_stale_phrases_fail(self):
        for phrase in ("针孔 I 选 Warm", "已通过真机验收", "不显示自定义菜单"):
            with self.subTest(phrase=phrase):
                tmp = self.tampered("doc-banned")
                text = (tmp.card / READ_ME).read_text(encoding="utf-8")
                tmp.write_file(READ_ME, (text + "\n" + phrase + "\n").encode("utf-8"))
                tmp.resign()
                self.assert_gate_fails(tmp.card)

    def test_list_txt_lf_fails(self):
        tmp = self.tampered("list-lf")
        data = (tmp.card / LIST_TXT).read_bytes()
        self.assertIn(b"\r\n", data)
        tmp.write_file(LIST_TXT, data.replace(b"\r\n", b"\n"))
        tmp.resign()
        self.assert_gate_fails(tmp.card)

    def test_sha256sums_extra_or_missing_entry_fails(self):
        tmp = self.tampered("sums-extra")
        sums = (tmp.card / "SHA256SUMS").read_text(encoding="utf-8")
        tmp.write_file("SHA256SUMS", (sums + "0" * 64 + "  EXTRA.TXT\n").encode("utf-8"))
        self.assert_gate_fails(tmp.card)

        tmp = self.tampered("sums-missing")
        lines = sums.splitlines(keepends=True)
        tmp.write_file("SHA256SUMS", "".join(lines[:-1]).encode("utf-8"))
        self.assert_gate_fails(tmp.card)

    def test_extra_payload_file_not_in_manifest_fails(self):
        tmp = self.tampered("extra-file")
        tmp.write_file("EP5MODS/EXTRA.E5P", b"extra")
        self.assert_gate_fails(tmp.card)

    def test_clean_packager_cli_produces_zip_and_report(self):
        if not self.packaged:
            self.skipTest("using existing deliverable fixture; packager CLI covered by real run")
        fixture = self.fixture
        self.assertTrue((fixture / "ep5-setup-quasilut-v1-candidate.zip").is_file())
        report = json.loads((fixture / "package-report.json").read_text(encoding="utf-8"))
        self.assertTrue(report["ok"])
        self.assertEqual(report["evidence_level"], "emu-verified")
        self.assertIs(report["installable"], False)
        self.assertIs(report["camera_ready"], False)
        self.assertIs(report["physical_camera_test"], False)

    def test_tier_zero_registration(self):
        source = (ROOT / "tools/run_plugin_tests.py").read_text(encoding="utf-8")
        self.assertIn('"tests.test_package_setup_quasilut_v1"', source)


if __name__ == "__main__":
    unittest.main()
