"""Run the EP5 plugin parity tiers and write one bound evidence file.

Every step records the exact command, the exit code, how many cases ran and how
many were skipped, so an unexplained skip cannot become a pass. The report also
binds the run to the git commit, the dirty state and the SHA-256 of the sources
that the tier is supposed to prove.

Tiers:
  0  host contracts that need only CPython (+ NumPy/Pillow for Studio): the card
     writer, EP5CFG01, the Studio preview and the LUT/MONO list grammars.
  1  C host contracts compiled by the system `cc` (EP5CFG01, frames, film FX).
  2  MN103 target model: 64+25 plugin core cases, the six grain load/stop/reload
     cases and E5P1 packaging. Needs `toolchains/mn103/bin` plus the pinned CPU
     emulator under `external/em10-fw`; without them the step is `blocked`.
  3  full native integration: production Stage1/core build, prepared cards and
     the REC/JPEG model. Same toolchain requirement as tier 2.

Typical use (Windows for tier 0, WSL for 1-3):

    python -X utf8 tools/run_plugin_tests.py --tier 0 --out build/evidence/tier0.json
    wsl --exec python3 tools/run_plugin_tests.py --tier 1-3 --out build/evidence/tier123.json
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
TIERS = ("0", "1", "2", "3")
TOOLCHAIN = ROOT / "toolchains/mn103/bin"
EMULATOR = ROOT / "external/em10-fw"
CPU_REVISION = "6adb3bef36239859ae3fcd94b0dbb7db6de6ffa1"

HOST_TESTS = ["tests.test_native_card_bridge", "tests.test_native_core_card",
              "tests.test_studio_preview", "tests.test_studio_cube",
              "tests.test_studio_app", "tests.test_lut_plugin_contract"]
C_HOST_TESTS = ["tests.test_plugin_config", "tests.test_photo_core_contract",
                "tests.test_film_fx", "tests.test_core_startup", "tests.test_module_manager"]

TIER_SPECS = {
    "0": {"needs": "python", "sources": [
        "ep5studio/native_card.py", "ep5studio/preview.py", "ep5studio/cube.py",
        "ep5studio/library.py", "ep5studio/app_v2.py", "ep5studio/wire.py",
        "tools/build_native_card.py", "tools/verify_native_card.py",
        "tools/prepare_native_core_card.py", "tests/test_native_card_bridge.py",
        "tests/test_native_core_card.py", "tests/test_studio_preview.py"]},
    "1": {"needs": "cc", "sources": [
        "firmware/core/plugin_config.h", "firmware/core/plugin_api.h",
        "firmware/core/photo_core.c", "firmware/core/startup.c", "firmware/film.c",
        "firmware/film_fx.c", "tests/test_plugin_config.py",
        "tests/test_photo_core_contract.py", "tests/test_film_fx.py"]},
    "2": {"needs": "mn103", "sources": [
        "plugins/film/plugin.c", "plugins/film/grain_plugin.c", "plugins/film/build_variant.py",
        "plugins/film/verify_target.py", "plugins/film/target_fixture.c", "plugins/lut/plugin.c",
        "firmware/lut.c", "firmware/film.c", "firmware/core/plugin_loader.c",
        "firmware/core/module_manager.c", "firmware/core/photo_core.c",
        "tools/verify_plugin_core.py", "tools/build_plugin.py"]},
    "3": {"needs": "mn103", "sources": [
        "firmware/core/stage1.c", "firmware/core/bootstrap.c", "firmware/core/native_runtime.c",
        "firmware/core/startup.c", "firmware/core/photo_core.c", "firmware/core/ep5_rec.c",
        "tools/verify_native_core.py", "tools/build_native_core.py",
        "tests/native_core_integration_probe.c"]},
}

COUNT = re.compile(r"Ran (\d+) tests? in ")
SKIP_LINE = re.compile(r"\.\.\. skipped(?: \((.*?)\)| '(.*?)')?\s*$")


def sha(path):
    return hashlib.sha256((ROOT / path).read_bytes()).hexdigest()


def git(*args):
    """Return (stdout, error). A child worktree stores a Windows gitdir path that
    git cannot resolve under WSL, so callers may pass --git-head explicitly."""
    try:
        result = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True,
                                timeout=60)
    except (OSError, subprocess.SubprocessError) as err:
        return "", str(err)
    return (result.stdout.strip(), result.stderr.strip())


def needs_report(needs):
    """Describe what the tier needs and why it may be blocked here."""
    if needs == "python":
        return {"available": True, "detail": sys.executable}
    if needs == "cc":
        found = shutil.which("cc")
        return {"available": bool(found), "detail": found or "no system cc"}
    if not sys.platform.startswith("linux"):
        return {"available": False,
                "detail": "the MN103 cross toolchain and CPU emulator are Linux binaries; "
                          "run this tier under WSL (wsl --exec python3 tools/run_plugin_tests.py ...)"}
    missing = []
    for name in ("gcc", "as", "ld", "objcopy", "objdump", "nm", "readelf"):
        found = shutil.which(f"mn10300-elf-{name}") or shutil.which(str(TOOLCHAIN / f"mn10300-elf-{name}"))
        if not found:
            missing.append(name)
    if not EMULATOR.is_dir():
        missing.append("external/em10-fw")
    if missing:
        return {"available": False,
                "detail": "missing MN103 target resources: " + ", ".join(missing) +
                          f"; expected toolchain at {TOOLCHAIN} and the CPU emulator revision "
                          f"{CPU_REVISION} under {EMULATOR}"}
    return {"available": True, "detail": f"{TOOLCHAIN}; cpu revision {CPU_REVISION}"}


def step(name, argv, tier):
    environment = dict(os.environ)
    environment["PYTHONPATH"] = os.pathsep.join(filter(None, ["tests", environment.get("PYTHONPATH")]))
    if tier in ("2", "3"):
        environment["PATH"] = os.pathsep.join([str(TOOLCHAIN), environment.get("PATH", "")])
    result = subprocess.run([str(part) for part in argv], cwd=ROOT, capture_output=True,
                            text=True, timeout=7200, env=environment)
    output = (result.stdout or "") + (result.stderr or "")
    ran = COUNT.search(output)
    skipped = 0
    reasons = []
    for line in output.splitlines():
        match = SKIP_LINE.search(line.strip())
        if match:
            reasons.append(match.group(1) or match.group(2) or "(no reason given)")
    tail = output.strip().splitlines()[-6:]
    if "skipped" in output:
        match = re.search(r"skipped=(\d+)", output)
        skipped = int(match.group(1)) if match else 0
    return dict(name=name, command=" ".join(str(part) for part in argv),
                exit_code=result.returncode, ok=result.returncode == 0,
                cases=int(ran.group(1)) if ran else None, skipped=skipped,
                skip_reasons=sorted(set(reasons)), summary_lines=tail,
                note=None if ran or result.returncode == 0 else
                "step did not report a unittest count; inspect summary_lines")


def steps_for(tier):
    python = sys.executable
    if tier == "0":
        return [("host-card-contract", [python, "-X", "utf8", "-m", "unittest", *HOST_TESTS, "-v"])]
    if tier == "1":
        return [("c-host-contract", [python, "-X", "utf8", "-m", "unittest", *C_HOST_TESTS, "-v"])]
    if tier == "2":
        return [("plugin-core-64-25", [python, "-X", "utf8", "tools/verify_plugin_core.py",
                                      "--out", "build/evidence/plugin-core"]),
                ("film-grain-target-6", [python, "-X", "utf8", "plugins/film/verify_target.py",
                                         "--out", "build/evidence/film-target"]),
                ("film-plugin-host", [python, "-X", "utf8", "-m", "unittest",
                                      "tests.test_film_plugin", "-v"])]
    return [("native-core-integration", [python, "-X", "utf8", "tools/verify_native_core.py",
                                         "--out", "build/evidence/native-core"]),
            ("native-card-model", [python, "-X", "utf8", "-m", "unittest",
                                   "tests.test_native_core", "tests.test_core_bootstrap", "-v"])]


def run(tiers, out, allow_blocked, git_head=None, git_branch=None):
    out = Path(out)
    if out.exists():
        raise FileExistsError(out)
    head, head_error = git("rev-parse", "HEAD")
    branch, branch_error = git("rev-parse", "--abbrev-ref", "HEAD")
    dirty, dirty_error = git("status", "--porcelain")
    if git_head is not None:
        head, branch = git_head, git_branch or ""
    report = dict(schema=1, tiers=tiers, installable=False, camera_ready=False,
                  physical_camera_test=False,
                  git_head=head, git_branch=branch,
                  git_dirty=(None if git_head is not None else bool(dirty)),
                  git_source=("argument" if git_head is not None else "git"),
                  git_error=None if head else (head_error or branch_error or dirty_error or
                                               "git could not resolve the worktree metadata"),
                  git_stderr=next((line for line in (head_error, branch_error, dirty_error)
                                   if line), None),
                  python=sys.version.split()[0], platform=platform.platform(),
                  cwd=str(ROOT),
                  cpu_revision=CPU_REVISION, records=[], blocked=[])
    for tier in tiers:
        spec = TIER_SPECS[tier]
        need = needs_report(spec["needs"])
        record = dict(tier=tier, requirement=need, sources={p: sha(p) for p in spec["sources"]},
                      steps=[])
        if not need["available"]:
            record["blocked"] = need["detail"]
            report["blocked"].append(dict(tier=tier, reason=need["detail"]))
        else:
            for name, argv in steps_for(tier):
                record["steps"].append(step(name, argv, tier))
        report["records"].append(record)
    failed = [s for r in report["records"] for s in r["steps"] if not s["ok"]]
    report["ok"] = not failed and (allow_blocked or not report["blocked"])
    report["skip_reasons"] = sorted({reason for r in report["records"] for s in r["steps"]
                                     for reason in s["skip_reasons"]})
    report["unexplained_skips"] = [s["name"] for r in report["records"] for s in r["steps"]
                                   if s["skipped"] and not s["skip_reasons"]]
    out.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(report, indent=2, ensure_ascii=False) + "\n"
    out.write_text(text, encoding="utf-8")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--tier", default="0", help="tier selection, e.g. 0, 1-3, 0-1 or 0,2")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--allow-blocked", action="store_true",
                        help="record a missing toolchain/emulator as blocked without failing")
    parser.add_argument("--list", action="store_true", help="only print the tier plan")
    parser.add_argument("--git-head", help="commit to record when git cannot resolve the "
                                          "worktree metadata (child worktree under WSL)")
    parser.add_argument("--git-branch", default="")
    args = parser.parse_args()
    tiers = []
    for part in args.tier.split(","):
        if "-" in part:
            low, high = part.split("-")
            tiers.extend(TIERS[TIERS.index(low):TIERS.index(high) + 1])
        else:
            tiers.append(part)
    unknown = [t for t in tiers if t not in TIERS]
    if unknown:
        parser.error(f"unknown tier(s): {unknown}")
    if args.list:
        print(json.dumps({t: dict(TIER_SPECS[t], steps=[name for name, _ in steps_for(t)])
                          for t in tiers}, indent=2))
        return
    report = run(tiers, args.out, args.allow_blocked, args.git_head, args.git_branch)
    print(json.dumps(dict(ok=report["ok"], git_head=report["git_head"],
                          blocked=report["blocked"],
                          steps=[(s["name"], s["exit_code"], s["cases"], s["skipped"])
                                 for r in report["records"] for s in r["steps"]],
                          out=str(args.out)), indent=2, ensure_ascii=False))
    if not report["ok"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
