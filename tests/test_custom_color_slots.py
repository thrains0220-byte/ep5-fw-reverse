import struct
import tempfile
import unittest
from pathlib import Path

from ep5studio.firmware import DEFAULT_ASSIGNMENT
from tools.build_custom_full import SLOT_MAP, build_custom, build_report, resolve_look
from tools.build_full_film import CPU_BASE, EFFECT_OFFSETS, SLOTS, _IDENTITY, _NEUTRAL_PTRS
from tools.native_film_curves_hq import HQ_LOOKS, build_hq_table

ROOT = Path(__file__).resolve().parents[1]
STOCK = ROOT / "data/ep5-stock/OLY_E_108_1800_0000_0000.BIN"
CUBE = "LUT_3D_SIZE 2\n" + "".join(
    f"{r} {g} {b}\n" for b in range(2) for g in range(2) for r in range(2))


class SlotInputs(unittest.TestCase):
    def test_relative_cube_uses_five_factory_knots_and_presets_keep_legacy_bytes(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "personal.CUBE"
            path.write_text(CUBE)
            cb, cr, _, fit = resolve_look(path.name, directory)
        self.assertEqual((cb, cr), (_IDENTITY, _IDENTITY))
        self.assertEqual(fit["mean_rgb8_error"], 0)
        look = HQ_LOOKS[0]
        cb, cr, _, _ = resolve_look(look.key, ".")
        self.assertEqual((cb, cr), (build_hq_table(look.cb_points), build_hq_table(look.cr_points)))


@unittest.skipUnless(STOCK.exists(), "official E-P5 1.8 required")
class StockSlotChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from external.oly_fw_analysis.tools import oly_container
        cls.stock = STOCK.read_bytes()
        cls.parse = staticmethod(oly_container.parse)

    def test_duplicate_and_missing_slot_rejected(self):
        entry = {"slot": "pinhole-ii", "look": "classicchrome_hq"}
        for slots in ([], [entry, entry], [{"slot": "invalid", "look": "x"}]):
            with self.subTest(slots=slots), self.assertRaises(ValueError):
                build_custom(self.stock, {"slots": slots})

    def test_identity_only_is_byte_identical_to_stock(self):
        with tempfile.TemporaryDirectory() as directory:
            (Path(directory) / "i.cube").write_text(CUBE)
            fw, slots = build_custom(self.stock, {"slots": [{"slot": "pinhole-ii", "look": "i.cube"}]},
                                     base_dir=directory)
        self.assertEqual(fw, self.stock)
        self.assertFalse(any(s["curve_changed"] or s["rerouted"] for s in slots))

    def test_partial_slots_leave_other_tables_and_all_art_handlers_at_factory(self):
        # Non-default order exercises reports and independent CMIO sources when
        # the soft-focus table also carries an assigned look.
        sid_list = ["pinhole-ii", "soft-focus"]
        entries = [{"slot": sid, "look": DEFAULT_ASSIGNMENT[sid]} for sid in sid_list]
        fw, slots = build_custom(self.stock, {"slots": entries})
        original, lang = (b.payload for b in self.parse(self.stock)[:2])
        actual, new_lang = (b.payload for b in self.parse(fw)[:2])
        for addr in EFFECT_OFFSETS:
            i = addr - CPU_BASE
            self.assertNotEqual(original[i:i+4], bytes(4))
            self.assertEqual(actual[i:i+4], original[i:i+4])
        for sid, n in SLOT_MAP.items():
            slot = SLOTS[n]
            i = slot["pair"] - CPU_BASE
            if sid in sid_list:
                cb, cr, _, _ = resolve_look(DEFAULT_ASSIGNMENT[sid], ".")
                self.assertEqual(actual[i:i+98], cb + cr)
            else:
                self.assertEqual(actual[i:i+98], original[i:i+98])
                for key in ("lang_off", "lang_zht_off"):
                    if key in slot:
                        offset = slot[key]
                        self.assertEqual(new_lang[offset:offset+8], lang[offset:offset+8])
        for (addr, _, _), idx in zip(SLOTS[SLOT_MAP["pinhole-ii"]]["cmio"], (1, 2, 4, 5)):
            self.assertEqual(struct.unpack_from("<I", actual, addr-CPU_BASE)[0], _NEUTRAL_PTRS[idx])
        report = build_report(slots, "fixture")
        self.assertEqual([s["slot"] for s in report["slots"] if s["look"]], ["soft-focus", "pinhole-ii"])
        self.assertEqual(report["effects"], "factory-preserved")
        self.assertFalse(report["hardware_verified"])
