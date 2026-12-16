import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
WINDOWS = os.name == "nt"

PROGRAM = r'''
#include <assert.h>
#include <stdint.h>
#include "art_lut_map.h"

int main(void)
{
    static const struct ep5_art_lut_route expected[3] = {
        {"LUT1", 69u, 602u, 73u, 106u, 105u, 1u, 1u, 6u, 0u},
        {"LUT2", 68u, 598u, 69u, 0u, 101u, 1u, 2u, 2u, 0u},
        {"LUT3", 62u, 583u, 96u, 165u, 109u, 1u, 3u, 12u, 0u},
    };
    for (uint8_t slot = 1; slot <= EP5_ART_LUT_SLOTS; ++slot) {
        const struct ep5_art_lut_route *r = ep5_art_lut_route(slot);
        assert(r);
        const struct ep5_art_lut_route *e = &expected[slot - 1u];
        assert(r->slot == slot);
        assert(r->plain_id == e->plain_id && r->icon_id == e->icon_id);
        assert(r->packet_mode == e->packet_mode &&
               r->packet_mode_alt == e->packet_mode_alt);
        assert(r->picture_mode == e->picture_mode && r->variant == e->variant);
        assert(r->look_slot == e->look_slot);
        assert(r->label[0] == e->label[0] && r->label[1] == e->label[1] &&
               r->label[2] == e->label[2] && r->label[3] == e->label[3] &&
               r->label[4] == 0);
    }
    assert(ep5_art_lut_route(0) == 0 && ep5_art_lut_route(4) == 0);

    assert(ep5_art_lut_slot_for_entry(69u) == 1u);
    assert(ep5_art_lut_slot_for_entry(602u) == 1u);
    assert(ep5_art_lut_slot_for_entry(68u) == 2u);
    assert(ep5_art_lut_slot_for_entry(598u) == 2u);
    assert(ep5_art_lut_slot_for_entry(62u) == 3u);
    assert(ep5_art_lut_slot_for_entry(583u) == 3u);
    assert(ep5_art_lut_slot_for_entry(0u) == 0u);
    assert(ep5_art_lut_slot_for_entry(73u) == 0u); /* packet mode is not an entry id */

    assert(ep5_art_lut_slot_for_mode(73u) == 1u);
    assert(ep5_art_lut_slot_for_mode(106u) == 1u);
    assert(ep5_art_lut_slot_for_mode(108u) == 1u);
    assert(ep5_art_lut_slot_for_mode(69u) == 2u);
    assert(ep5_art_lut_slot_for_mode(96u) == 3u);
    assert(ep5_art_lut_slot_for_mode(165u) == 3u);
    assert(ep5_art_lut_slot_for_mode(0u) == 0u);
    assert(ep5_art_lut_slot_for_mode(99u) == 0u);

    assert(ep5_art_lut_slot_for_picture(101u, 1u) == 2u);
    assert(ep5_art_lut_slot_for_picture(113u, 1u) == 2u);
    assert(ep5_art_lut_slot_for_picture(101u, 2u) == 0u);
    for (uint8_t v = 1; v <= 3; ++v)
        assert(ep5_art_lut_slot_for_picture(105u, v) == 1u);
    assert(ep5_art_lut_slot_for_picture(105u, 0u) == 0u);
    assert(ep5_art_lut_slot_for_picture(105u, 4u) == 0u);
    assert(ep5_art_lut_slot_for_picture(109u, 1u) == 3u);
    assert(ep5_art_lut_slot_for_picture(109u, 2u) == 0u);
    assert(ep5_art_lut_slot_for_picture(100u, 1u) == 0u);
    return 0;
}
'''


@unittest.skipUnless((WINDOWS and shutil.which("wsl.exe")) or
                     (sys.platform.startswith("linux") and shutil.which("cc")),
                     "requires Linux cc or WSL with cc")
class ArtLutMapTests(unittest.TestCase):
    def test_table_matches_renamed_language_ids_and_selects_slots(self):
        from tools import rename_art_entries as rename
        expected = {69: "LUT1", 602: "LUT1", 68: "LUT2", 598: "LUT2",
                    62: "LUT3", 583: "LUT3"}
        self.assertEqual(rename.DEFAULT_RENAMES, expected)
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "art_lut_map_test.c"
            source.write_text(PROGRAM, encoding="utf-8")
            exe = str(Path(tmp) / "art-lut-map-test")
            prefix = []
            if WINDOWS:
                prefix = ["wsl.exe", "--cd", str(ROOT), "-e"]
                exe = subprocess.run([*prefix, "wslpath", "-a", exe],
                                     capture_output=True, check=True, timeout=30
                                     ).stdout.decode().strip()
                source_arg = subprocess.run([*prefix, "wslpath", "-a", str(source)],
                                            capture_output=True, check=True, timeout=30
                                            ).stdout.decode().strip()
            else:
                source_arg = str(source)
            compiled = subprocess.run(
                [*prefix, "cc", "-std=c99", "-O1", "-Wall", "-Wextra", "-Werror",
                 "-ffreestanding", "-fno-builtin", "-fno-pie", "-no-pie",
                 "-Ifirmware/core", source_arg, "firmware/core/art_lut_map.c",
                 "-o", exe], cwd=ROOT, capture_output=True, timeout=90)
            if compiled.returncode:
                self.fail(compiled.stderr.decode("utf-8", errors="replace"))
            result = subprocess.run([*prefix, exe], cwd=ROOT, capture_output=True, timeout=30)
            self.assertEqual(result.returncode, 0,
                             result.stderr.decode("utf-8", errors="replace"))


if __name__ == "__main__":
    unittest.main()
