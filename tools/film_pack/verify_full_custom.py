"""Verify a factory-preserving custom build against its slot report and labels.
Usage: python3 tools/film_pack/verify_full_custom.py <fw_dir> <labels_json>
labels_json: [{"off": "0x2ce1f8", "want": "人像柔暖"}, ...]
"""
import hashlib, json, subprocess, sys, tempfile
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))
from external.oly_fw_analysis.tools import oly_container
from tools.native_film_curves_hq import pack_axis

fw_dir = Path(sys.argv[1])
labels = json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))
report = json.loads((fw_dir / "full-report.json").read_text(encoding="utf-8"))
fw = fw_dir / "DCOLYMP/E1089999.BIN"
if hashlib.sha256(fw.read_bytes()).hexdigest() != report["firmware_sha256"]:
    sys.exit("slot report firmware digest mismatch")
stock = ROOT / "data/ep5-stock/OLY_E_108_1800_0000_0000.BIN"
runner = ROOT / "build/chroma-dump/ep5-contract-probe"
scratch = tempfile.TemporaryDirectory(dir=ROOT / "build")
build = Path(scratch.name)

PHOTO = [69, 73, 106, 108, 86, 91, 153]
SHARED = [78, 82, 107, 109, 88, 93, 154]
NEUTRAL_ANCHOR = 72
EFFECT_OFFSETS = [
    0x7e40b810, 0x7e40b639, 0x7e40b87a, 0x7e40b679, 0x7e40b651,
    0x7e40b661, 0x7e40b682, 0x7e40b641, 0x7e40b649, 0x7e40b659,
    0x7e40b7e1, 0x7e40b669, 0x7e40b671,
]

def words(path, tag):
    main = build / f"{tag}.main"
    main.write_bytes(oly_container.parse(path.read_bytes())[0].payload)
    out = subprocess.run([str(runner), str(main), "chroma"], capture_output=True, text=True, timeout=60)
    if out.returncode:
        print("PROBE FAIL", out.stderr[-1500:]); sys.exit(1)
    return json.loads(out.stdout)

sw = words(stock, "stock")
fwc = words(fw, "custom")
changed = [i for i in range(256) if sw[i]["words"] != fwc[i]["words"]]
rerouted = [i for i in range(256) if sw[i]["pointers"] != fwc[i]["pointers"]]
print("changed modes:", changed)
print("rerouted modes:", rerouted)

shared_ok = all(fwc[m]["words"] == sw[NEUTRAL_ANCHOR]["words"] for m in SHARED)
slots = report["slots"]
if len(slots) != len(PHOTO) or report.get("effects") != "factory-preserved":
    sys.exit("expected current seven-slot factory-preserving build report")
expected_changed = [m for m, s in zip(PHOTO, slots) if s["curve_changed"]]
expected_rerouted = [m for m, s in zip(SHARED, slots) if s["rerouted"]]
shared_ptrs_ok = all(fwc[m]["pointers"] == sw[NEUTRAL_ANCHOR]["pointers"] for m in expected_rerouted)
others_words = [i for i in range(256) if i not in PHOTO and sw[i]["words"] != fwc[i]["words"]]
others_ptrs = [i for i in range(256) if i not in SHARED and sw[i]["pointers"] != fwc[i]["pointers"]]
print("shared factory-neutral:", shared_ok)
print("shared pointers -> neutral anchor:", shared_ptrs_ok)
print("other modes changed words (must be empty):", others_words)
print("other modes changed pointers (must be empty):", others_ptrs)

fw_payload = oly_container.parse(fw.read_bytes())[0].payload
B = 0x7e101020
stock_payload = oly_container.parse(stock.read_bytes())[0].payload
preserved = all(fw_payload[a-B:a-B+4] == stock_payload[a-B:a-B+4] != bytes(4) for a in EFFECT_OFFSETS)
print("all factory ART handlers preserved:", preserved)
tables_match = all(fwc[m]["words"] == pack_axis(bytes.fromhex(s["cb_table_hex"])) +
                   pack_axis(bytes.fromhex(s["cr_table_hex"])) for m, s in zip(PHOTO, slots) if s["look"])
print("assigned curves match writer output:", tables_match)

blocks = oly_container.parse(fw.read_bytes())
lang = blocks[1].payload
label_ok = True
for item in labels:
    off = int(item["off"], 16) if isinstance(item["off"], str) else item["off"]
    want = item["want"]
    raw = lang[off:off+14]
    text = raw.decode("utf-16-le").split("\0")[0]
    good = text == want
    label_ok &= good
    print(f"  label @{off:#x}: {text!r} {'OK' if good else 'FAIL'}")

ok = (sorted(changed) == sorted(expected_changed) and sorted(rerouted) == sorted(expected_rerouted)
      and shared_ok and shared_ptrs_ok and preserved and tables_match
      and not others_words and not others_ptrs and label_ok)
print("WRITER VERIFY", "PASS" if ok else "FAIL")
sys.exit(0 if ok else 1)
