"""Run the EP5 plugin parity tiers and write one bound evidence file.

Every step records the exact command, the exit code, how many cases ran and how
many were skipped, so an unexplained skip cannot become a pass. The report also
binds the run to the git commit, the dirty state and the SHA-256 of the sources
that the tier is supposed to prove.

Tiers:
  0  host contracts that need only CPython (+ NumPy/Pillow for Studio): the card
     writer, EP5CFG01, the Studio preview and the LUT/MONO list grammars.
  1  C host contracts compiled by the system `cc` (EP5CFG01, frames, film FX, the
     LUT plugin C contract and the plugin ABI/pointer-width contract).
  2  MN103 target model: 64+25 plugin core cases, the six grain load/stop/reload
     cases, E5P1 packaging and the eight W5 boot-gate / buffer-guard cases. Needs
     `toolchains/mn103/bin` plus the pinned CPU emulator under `external/em10-fw`;
     without them the step is `blocked`.
  3  full native integration: production Stage1/core build, prepared cards and
     the REC/JPEG model, plus the W15/W16 route-B display-layer cases (the
     static caller/op-ring contract and the model probe that measures whether a
     caller buffer is ever read). Same toolchain requirement as tier 2.
  gui  the real Tk card-dialog cases (`tests.test_studio_gui`). Without a display
     the tier is recorded as `blocked`, never as a silent skip; when the display
     probe succeeds a skip inside the tier fails the run.

Every step writes into a run-unique directory (`<out-stem>.steps/<tier>/<name>`),
so two runs in the same worktree cannot collide. `--force` overwrites the
previous evidence file and lets the same command be re-run unchanged.

Typical use (Windows for tier 0, WSL for 1-3):

    python -X utf8 tools/run_plugin_tests.py --tier 0 --out build/evidence/tier0.json
    python -X utf8 tools/run_plugin_tests.py --tier gui --out build/evidence/gui.json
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
TIERS = ("0", "1", "2", "3", "gui")
TOOLCHAIN = ROOT / "toolchains/mn103/bin"
EMULATOR = ROOT / "external/em10-fw"
CPU_REVISION = "6adb3bef36239859ae3fcd94b0dbb7db6de6ffa1"

# The LUT plugin C contract and the plugin ABI contract need a real `cc` (and,
# for the MN103 layout case, the local target GCC), so they live in tier 1.
# Tier 0 therefore has no compiler-dependent skip at all.
HOST_TESTS = ["tests.test_native_card_bridge", "tests.test_native_core_card",
              "tests.test_studio_preview", "tests.test_studio_cube",
              "tests.test_studio_app", "tests.test_evidence_package",
              "tests.test_stock_identity", "tests.test_card_package_gate",
              "tests.test_qlut", "tests.test_package_setup_quasilut_v1"]
C_HOST_TESTS = ["tests.test_plugin_config", "tests.test_photo_core_contract",
                "tests.test_film_fx", "tests.test_core_startup", "tests.test_module_manager",
                "tests.test_boot_policy", "tests.test_boot_status", "tests.test_dma_guard",
                "tests.test_lut_plugin_contract", "tests.test_plugin_contract",
                "tests.test_lut_camera_menu", "tests.test_camera_ui", "tests.test_ui_plugin",
                "tests.test_ui_static", "tests.test_ui_service", "tests.test_qlut_loader"]
GUI_TESTS = ["tests.test_studio_gui"]

GUI_PROBE = ("import tkinter\n"
             "root = tkinter.Tk()\n"
             "root.withdraw()\n"
             "root.destroy()\n")

TIER_SPECS = {
    "0": {"needs": "python", "sources": [
        "ep5studio/native_card.py", "ep5studio/preview.py", "ep5studio/cube.py",
        "ep5studio/library.py", "ep5studio/app_v2.py", "ep5studio/wire.py",
        "tools/build_native_card.py", "tools/verify_native_card.py",
        "tools/prepare_native_core_card.py", "tools/package_native_core.py",
        "tests/test_native_card_bridge.py", "tests/test_native_core_card.py",
        "tests/test_studio_preview.py", "tests/test_evidence_package.py",
        "tools/stock_identity.py", "tools/verify_recovery_card.py",
        "tests/test_stock_identity.py", "tools/card_package.py", "tools/card_docs.py",
        "tests/test_card_package_gate.py", "ep5studio/qlut.py", "tests/test_qlut.py",
        "tools/compile_qlut.py", "docs/EP5_QLUT_FORMAT.md",
        "tools/verify_v1_package_gate.py", "tools/package_setup_quasilut_v1.py",
        "tests/test_package_setup_quasilut_v1.py", "tools/setup_menu_hook.py"]},
    "1": {"needs": "cc", "sources": [
        "firmware/core/plugin_config.h", "firmware/core/plugin_api.h",
        "firmware/core/photo_core.c", "firmware/core/startup.c", "firmware/film.c",
        "firmware/lut.c", "firmware/film_fx.c", "plugins/lut/plugin.c",
        "tests/test_plugin_config.py", "tests/test_photo_core_contract.py",
        "tests/test_film_fx.py", "tests/test_core_startup.py",
        "tests/test_module_manager.py", "tests/test_lut_plugin_contract.py",
        "tests/test_plugin_contract.py", "tests/fixtures/plugin_abi_target.c",
        "firmware/core/boot_policy.c", "firmware/core/boot_policy.h",
        "firmware/core/dma_guard.c", "firmware/core/dma_guard.h",
        "tests/test_boot_policy.py", "tests/test_boot_status.py", "tests/test_dma_guard.py",
        "tests/fixtures/boot_policy_host.c", "tests/fixtures/boot_status_host.c",
        "tests/fixtures/dma_guard_host.c", "tools/stock_identity.py",
        "firmware/core/camera_ui_api.h", "firmware/core/photo_mode.h",
        "firmware/camera_ui.h", "firmware/camera_ui.c",
        "firmware/camera_ui_gui.h", "firmware/camera_ui_gui.c",
        "firmware/lut_camera_menu.c", "firmware/lut_bank.c", "firmware/lut_menu.c",
        "firmware/lut_menu_adapter.c", "firmware/look_store.c",
        "tests/test_camera_ui.c", "tests/test_camera_ui.py",
        "tests/test_lut_camera_menu.c", "tests/test_lut_camera_menu.py",
        "plugins/ui/plugin.c", "plugins/ui/ui_plugin.h",
        "tests/test_ui_plugin.c", "tests/test_ui_plugin.py",
        "firmware/lut_job.c", "firmware/lut_menu_index.c", "firmware/lut_wheel.c",
        "firmware/lut_wheel_view.c", "firmware/lut_wheel_draw.c",
        "firmware/core/ui_static.c", "firmware/core/ui_static.h",
        "tests/test_ui_static.py", "tests/fixtures/ui_static_host.c",
        "firmware/core/camera_ui_service.c", "firmware/core/camera_ui_service.h",
        "firmware/core/ui_owner.c", "firmware/core/ui_owner.h",
        "firmware/core/setup_state.h", "tools/setup_menu_hook.py",
        "firmware/core/native_api.h", "firmware/core/photo_core.c", "firmware/core/photo_core.h",
        "tests/test_ui_service.py", "tests/fixtures/ui_service_host.c",
        "tests/test_ui_memory_audit.py", "tools/audit_ui_memory.py",
        "tests/fixtures/ui_memory_manifest.json",
        "firmware/core/qlut_loader.c", "firmware/core/qlut_loader.h",
        "tests/test_qlut_loader.py", "tests/fixtures/qlut_loader_host.c"]},
    "2": {"needs": "mn103", "sources": [
        "plugins/film/plugin.c", "plugins/film/grain_plugin.c", "plugins/film/build_variant.py",
        "plugins/film/verify_target.py", "plugins/film/target_fixture.c", "plugins/lut/plugin.c",
        "firmware/lut.c", "firmware/film.c", "firmware/core/plugin_loader.c",
        "firmware/core/module_manager.c", "firmware/core/photo_core.c",
        "tools/verify_plugin_core.py", "tools/build_plugin.py",
        "firmware/core/stage1.c", "firmware/core/bootstrap.c",
        "firmware/core/boot_policy.c", "firmware/core/dma_guard.c",
        "firmware/core/ui_owner.c", "firmware/core/ui_owner.h",
        "firmware/core/setup_state.h",
        "firmware/core/camera_ui_service.c", "firmware/core/native_api.h",
        "tests/fixtures/w5_guard_target.c", "tests/fixtures/w5_guard_probe.c",
        "tests/fixtures/plugin_core_target.ld", "plugins/film/target_fixture.ld",
        "tests/fixtures/w5_target.ld", "tools/verify_w5_guard.py",
        "plugins/ui/plugin.c", "plugins/ui/ui_plugin.h",
        "tests/fixtures/ui_core_target.c", "tests/fixtures/ui_core_target.ld",
        "tools/ep5_ui_smoke_probe.c", "tools/verify_ui_smoke.py", "tools/build_camera_ui.py",
        "firmware/camera_ui.c", "firmware/camera_ui_gui.c", "firmware/core/camera_ui_api.h",
        "firmware/lut_camera_menu.c", "firmware/lut_bank.c", "firmware/lut_job.c",
        "firmware/lut_menu.c", "firmware/lut_menu_index.c", "firmware/look_store.c",
        "firmware/lut_menu_adapter.c", "firmware/lut_wheel.c", "firmware/lut_wheel_view.c",
        "firmware/lut_wheel_draw.c"]},
    "3": {"needs": "mn103", "sources": [
        "firmware/core/stage1.c", "firmware/core/bootstrap.c", "firmware/core/native_runtime.c",
        "firmware/core/qlut_loader.c", "firmware/core/qlut_loader.h",
        "firmware/core/startup.c", "firmware/core/photo_core.c", "firmware/core/ep5_rec.c",
        "firmware/core/boot_policy.c", "firmware/core/dma_guard.c",
        "firmware/core/photo_mode.h", "firmware/core/native_api.h",
        "firmware/core/ui_static.c", "firmware/core/ui_static.h",
        "tools/build_ui_static.py", "tools/audit_ui_final.py",
        "firmware/core/camera_ui_service.c", "firmware/core/camera_ui_service.h",
        "firmware/core/ui_owner.c", "firmware/core/ui_owner.h",
        "firmware/core/setup_state.h", "tools/setup_menu_hook.py",
        "tools/verify_native_core.py", "tools/build_native_core.py",
        "tools/stock_identity.py", "tests/native_core_integration_probe.c",
        "tools/validate_ui_bind_probe.py", "tools/ep5_ui_bind_probe.c",
        "tests/fixtures/ui_bind_target.c", "tests/fixtures/ui_bind_target.ld",
        "firmware/core/native_veneers.S", "firmware/core/stage1.ld",
        # W16: the W15 route-B evidence is part of this tier. The static case
        # pins the display-layer contract to bytes; the model case runs the
        # real Disp_LayerCustom and measures the caller buffer.
        "tools/inspect_surface_route_b.py", "tests/test_surface_route_b.py",
        "tools/ep5_surface_probe.c", "tools/validate_surface_probe.py",
        "tests/test_surface_probe.py",
        # W19: the delivery layout gate and the tier-3 negative control.
        "tools/card_package.py", "tools/card_docs.py", "tools/verify_card_package.py",
        "tools/build_native_core_trial.py", "tools/film_update.py", "tools/inspect_ep5.py"]},
    "gui": {"needs": "gui", "sources": [
        "ep5studio/app.py", "ep5studio/app_v2.py", "ep5studio/card_zip.py",
        "ep5studio/library.py", "ep5studio/native_card.py", "ep5studio/wire.py",
        "tests/test_studio_gui.py"]},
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
    if needs == "gui":
        try:
            probe = subprocess.run([sys.executable, "-X", "utf8", "-c", GUI_PROBE],
                                   capture_output=True, text=True, timeout=180)
        except (OSError, subprocess.SubprocessError) as err:
            return {"available": False, "detail": f"Tk display probe failed: {err}"}
        if probe.returncode == 0:
            return {"available": True, "detail": "Tk display probe opened and closed a window"}
        lines = (probe.stderr or probe.stdout or "").strip().splitlines()
        return {"available": False,
                "detail": "no Tk display for the GUI cases, recorded as blocked (not skipped): " +
                          (lines[-1] if lines else f"probe exit {probe.returncode}")}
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


def last_json(text):
    """Return the last complete JSON value printed by a step script, else None."""
    for start in reversed([i for i, char in enumerate(text) if char in "[{"]):
        try:
            return json.loads(text[start:])
        except json.JSONDecodeError:
            continue
    return None


def step(name, argv, tier, counts=None, cleanup=None, no_skip=False):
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
    # Script-style steps print a JSON summary instead of `Ran N tests`. Parse it
    # so a successful step cannot look like it has no cases.
    details = None
    script_cases = None
    parsed = None if ran else last_json(output)
    if isinstance(parsed, list):
        script_cases, details = len(parsed), {"cases": len(parsed)}
    elif isinstance(parsed, dict):
        keys = [key for key in (counts or ()) if isinstance(parsed.get(key), int)]
        if keys:
            script_cases = sum(parsed[key] for key in keys)
            details = {key: parsed[key] for key in keys}
        elif isinstance(parsed.get("cases"), int):
            script_cases, details = parsed["cases"], {"cases": parsed["cases"]}
    cases = int(ran.group(1)) if ran else script_cases
    if result.returncode != 0:
        note = "non-zero exit; inspect summary_lines"
    elif cases is None:
        note = "this step reported no case count; inspect summary_lines"
    elif details:
        note = "cases parsed from step JSON: " + ", ".join(f"{k}={v}" for k, v in details.items())
    else:
        note = "cases parsed from the unittest count"
    ok = result.returncode == 0
    if no_skip and skipped:
        ok = False
        note += "; this tier must not skip, but the display probe reported a usable display"
    return dict(name=name, command=" ".join(str(part) for part in argv),
                exit_code=result.returncode, ok=ok, cases=cases, details=details,
                skipped=skipped, skip_reasons=sorted(set(reasons)), summary_lines=tail,
                note=note, cleanup=cleanup)


def steps_for(tier, work):
    """Return the step plan for one tier; every output lives under `work`."""
    python = sys.executable
    work = Path(work)
    if tier == "0":
        return [dict(name="host-card-contract",
                     argv=[python, "-X", "utf8", "-m", "unittest", *HOST_TESTS, "-v"])]
    if tier == "1":
        return [dict(name="c-host-contract",
                     argv=[python, "-X", "utf8", "-m", "unittest", *C_HOST_TESTS, "-v"])]
    if tier == "gui":
        return [dict(name="native-card-gui", no_skip=True,
                     argv=[python, "-X", "utf8", "-m", "unittest", *GUI_TESTS, "-v"])]
    if tier == "2":
        return [dict(name="plugin-core-64-25",
                     argv=[python, "-X", "utf8", "tools/verify_plugin_core.py",
                           "--out", str(work / "plugin-core")],
                     out_dir=work / "plugin-core",
                     counts=("photo_cases", "malformed_cases")),
                dict(name="film-grain-target-6",
                     argv=[python, "-X", "utf8", "plugins/film/verify_target.py",
                           "--out", str(work / "film-target")],
                     out_dir=work / "film-target", counts=("cases",)),
                dict(name="film-plugin-host",
                     argv=[python, "-X", "utf8", "-m", "unittest",
                           "tests.test_film_plugin", "-v"]),
                dict(name="w5-boot-guard-target-18",
                     argv=[python, "-X", "utf8", "tools/verify_w5_guard.py",
                           "--out", str(work / "w5-guard")],
                     out_dir=work / "w5-guard"),
                dict(name="ui-module-load-smoke",
                     argv=[python, "-X", "utf8", "tools/verify_ui_smoke.py",
                           "--out", str(work / "ui-smoke")],
                     out_dir=work / "ui-smoke", counts=("cases",))]
    return [dict(name="native-core-integration",
                 argv=[python, "-X", "utf8", "tools/verify_native_core.py",
                       "--out", str(work / "native-core")],
                 out_dir=work / "native-core"),
            dict(name="ui-hook-binding",
                 argv=[python, "-X", "utf8", "tools/validate_ui_bind_probe.py",
                       "--out", str(work / "ui-hook-binding")],
                 out_dir=work / "ui-hook-binding"),
            dict(name="native-card-model",
                 argv=[python, "-X", "utf8", "-m", "unittest",
                       "tests.test_native_core", "tests.test_core_bootstrap", "-v"]),
            dict(name="ui-surface-route-b-static",
                 argv=[python, "-X", "utf8", "-m", "unittest",
                       "tests.test_surface_route_b", "-v"]),
            dict(name="ui-surface-route-b-model",
                 argv=[python, "-X", "utf8", "-m", "unittest",
                       "tests.test_surface_probe", "-v"]),
            dict(name="ui-art-row-text-edge",
                 argv=[python, "-X", "utf8", "-m", "unittest",
                       "tests.test_art_row_text_edge", "-v"]),
            dict(name="ui-art-row-runtime",
                 argv=[python, "-X", "utf8", "-m", "unittest",
                       "tests.test_art_row_runtime", "-v"]),
            dict(name="card-package-deployability",
                 argv=[python, "-X", "utf8", "tools/verify_card_package.py",
                       "--build", str(work / "native-core"),
                       "--out", str(work / "card-package"),
                       "--json", str(work / "card-package.json")],
                 out_dir=work / "card-package", counts=("cases",))]


def run(tiers, out, allow_blocked, git_head=None, git_branch=None, force=False):
    out = Path(out)
    if out.exists():
        if not force:
            raise FileExistsError(out)
        out.unlink()
    # Run-level unique step output: nothing here can collide with an earlier run.
    absolute = out if out.is_absolute() else ROOT / out
    work = absolute.parent / f"{out.stem}.steps"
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
                  step_output_root=str(work), step_outputs_run_unique=True,
                  ci_run=False,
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
            for plan in steps_for(tier, work / tier):
                cleanup = None
                step_out = plan.get("out_dir")
                if step_out is not None and Path(step_out).exists():
                    shutil.rmtree(step_out)
                    cleanup = f"removed the previous run's own step output {step_out}"
                record["steps"].append(
                    step(plan["name"], plan["argv"], tier, plan.get("counts"), cleanup,
                         bool(plan.get("no_skip"))))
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
    parser.add_argument("--force", action="store_true",
                        help="overwrite the evidence file and this run's step outputs "
                             "(step directories are always run-unique)")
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
        print(json.dumps({t: dict(TIER_SPECS[t], steps=[s["name"] for s in
                                                       steps_for(t, Path("<out-stem>.steps") / t)])
                          for t in tiers}, indent=2))
        return
    report = run(tiers, args.out, args.allow_blocked, args.git_head, args.git_branch, args.force)
    print(json.dumps(dict(ok=report["ok"], git_head=report["git_head"],
                          blocked=report["blocked"],
                          steps=[(s["name"], s["exit_code"], s["cases"], s["skipped"], s["details"])
                                 for r in report["records"] for s in r["steps"]],
                          out=str(args.out)), indent=2, ensure_ascii=False))
    if not report["ok"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
