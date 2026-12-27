"""Build the W9 camera-UI service as an independent MN103 E5P1 module.

The module packages plugins/ui/plugin.c plus the camera_ui service, the GUI
adapter and every lut/look/store module the service depends on. It is loaded
by ep5_plugin_load into a loader-assigned arena (E5P1 MAX_MEMORY 0x40000);
it is never linked into CORE.BIN and does not touch the 20,480-byte core slot.

Runs on Linux/WSL with the pinned MN103 toolchain under toolchains/mn103/bin.
"""
import argparse
import json
import os
from pathlib import Path

from tools.build_plugin import ROOT, build_plugin

# Same dependency closure as the W7 host vertical slice (tests/test_camera_ui.py).
# W20 sync: the local W18/W19 ART closure (camera_ui_art slot-58 bridge and the
# ui_page adapter) is opt-in through EP5_CAMERA_UI_ART_ENABLE=1; the default
# build is the 12-27 main path with the bridge compiled out.
ART_ENABLED = os.environ.get("EP5_CAMERA_UI_ART_ENABLE", "0") == "1"
MODULES = ("camera_ui", "camera_ui_gui", "lut_camera_menu", "lut_bank", "lut_job",
           "lut_menu", "lut_menu_index", "look_store", "lut_menu_adapter",
           "lut_wheel", "lut_wheel_view", "lut_wheel_draw")
if ART_ENABLED:
    MODULES = ("camera_ui", "camera_ui_gui", "camera_ui_art", "ui_page", *MODULES[2:])


def build_camera_ui(out_dir):
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    entry = ROOT / "plugins/ui/plugin.c"
    extra = [ROOT / "firmware" / f"{name}.c" for name in MODULES]
    # Switch jump tables emit R_MN10300_SYM_DIFF pairs the E5P1 packager
    # does not carry; if/else chains keep the module plain ABS32/PCREL only.
    # libgcc members (clz) arrive with debug sections; strip them at link so
    # the packaged ELF carries only allocated sections and their relocations.
    report = build_plugin(entry, out / "UI.ep5p", extra,
                          ("-fno-jump-tables", "-Wl,--strip-debug",
                           *(("-ffunction-sections", "-fdata-sections", "-Wl,--gc-sections,-u,_ep5_plugin_stop")
                             if ART_ENABLED else ()),
                           "-DEP5_CAMERA_UI_ART_ENABLE=%d" % (1 if ART_ENABLED else 0)))
    report.update(
        module="camera_ui",
        entry="plugins/ui/plugin.c",
        sources=[str(entry.relative_to(ROOT))] + [str(p.relative_to(ROOT)) for p in extra],
        placement="E5P1 zero-linked module; ep5_plugin_load assigns the arena at runtime",
        max_memory_bytes=0x40000,
        core_bin_affected=False,
        service="EP5_CORE_CAMERA_UI (ABI v2 additive extension)",
    )
    (out / "UI.manifest.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "build/ui-module")
    args = parser.parse_args()
    print(json.dumps(build_camera_ui(args.out), indent=2))