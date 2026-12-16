#!/usr/bin/env python3
"""Build and execute the W5 boot-policy / buffer-guard target cases on MN103.

The fixture links the production `stage1.c`, `bootstrap.c`, `boot_policy.c` and
`dma_guard.c` at synthetic emulator addresses and drives them with synthetic
scenario inputs. It proves the loader gate, the abort breaker and the buffer
state machine execute as target machine code; it does not prove camera cache,
DMA, ISP or recovery behaviour.
"""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.native_probe import REVISION, build_probe  # noqa: E402

X = ROOT / "toolchains/mn103/bin"


def checked(command):
    result = subprocess.run([str(part) for part in command], capture_output=True, text=True,
                            timeout=180)
    if result.returncode:
        raise RuntimeError(f"Command failed: {command}\n{result.stdout[-2000:]}\n"
                           f"{result.stderr[-6000:]}")
    return result.stdout


def build_target(out):
    out.mkdir(parents=True, exist_ok=True)
    elf, binary = out / "w5-target.elf", out / "w5-target.bin"
    sources = [ROOT / "tests/fixtures/w5_guard_target.c", ROOT / "firmware/core/stage1.c",
               ROOT / "firmware/core/bootstrap.c", ROOT / "firmware/core/boot_policy.c",
               ROOT / "firmware/core/boot_status.c", ROOT / "firmware/core/dma_guard.c",
               ROOT / "firmware/core/ui_owner.c", ROOT / "firmware/core/ui_art_bank.c",
               ROOT / "firmware/core/ui_stat.c", ROOT / "firmware/core/runtime.c"]
    flags = ["-std=c99", "-Os", "-mno-am33", "-ffreestanding", "-fno-builtin",
             "-fno-tree-loop-distribute-patterns", "-fno-pic", "-fno-common",
             "-ffunction-sections", "-fdata-sections", "-Wall", "-Wextra", "-Werror",
             "-nostdlib", "-I", ROOT / "firmware", "-I", ROOT / "firmware/core"]
    checked([X / "mn10300-elf-gcc", *flags, *sources,
             "-T", ROOT / "tests/fixtures/w5_target.ld", "-Wl,--gc-sections",
             "-lgcc", "-o", elf])
    plain = checked([X / "mn10300-elf-objdump", "-d", "-m", "mn10300", elf]).splitlines()[3:]
    extended = checked([X / "mn10300-elf-objdump", "-d", "-m", "am33-2", elf]).splitlines()[3:]
    if plain != extended:
        raise ValueError("target fixture contains instructions that decode differently as AM33")
    (out / "w5-target.s").write_text("\n".join(plain) + "\n")
    checked([X / "mn10300-elf-objcopy", "-O", "binary", elf, binary])
    return binary


def require(condition, case, message):
    if not condition:
        raise AssertionError(f"{case}: {message}")


def verify(out):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    if any(out.iterdir()):
        raise ValueError(f"target output directory must be empty: {out}")
    core = build_target(out)
    runner = build_probe(ROOT / "tests/fixtures/w5_guard_probe.c", out / "cpu")
    cases = []
    for scenario in range(18):
        run = subprocess.run([str(runner), str(core), str(scenario)], capture_output=True,
                             text=True, timeout=120)
        if run.returncode:
            raise RuntimeError(f"scenario {scenario}: {run.stdout}\n{run.stderr}")
        case = json.loads(run.stdout)
        words = case["words"]
        require(words[0] == scenario, scenario, "the fixture reported a different scenario")
        if scenario == 0:
            # OK+power SD update entry: the candidate card is never read.
            require(words[8] == 0, scenario, f"SD update entry opened the card {words[8]} times")
            require(words[1] == 0 and words[2] == 1, scenario, "the policy did not hold STOCK")
            require(words[6] == 0, scenario, "add-ons stayed armed during an update entry")
            require(words[9] == 0 and words[10] == 1, scenario, "the hooks left the stock path")
        elif scenario == 1:
            require(words[8] == 0, scenario, f"USB update entry opened the card {words[8]} times")
            require(words[1] == 0 and words[2] == 1, scenario, "the policy did not hold STOCK")
            require(words[3] == 2, scenario, "the recorded entry is not the USB update entry")
        elif scenario == 2:
            require(words[8] == 0, scenario, f"watchdog reset opened the card {words[8]} times")
            require(words[2] == 2, scenario, "the recorded reason is not the watchdog hold")
            require(words[4] == 1, scenario, "the recorded reset cause is not watchdog")
        elif scenario == 3:
            require(words[8] == 0, scenario, f"unknown reset opened the card {words[8]} times")
            require(words[2] == 3, scenario, "the recorded reason is not the unknown-reset hold")
        elif scenario == 4:
            # Cold boot without CORE.BIN: three attempts, then the breaker is open.
            require(words[5] == 3, scenario, f"expected 3 abnormal attempts, saw {words[5]}")
            require(words[6] == 0, scenario, "add-ons stayed armed after the breaker opened")
            require(words[1] == 0, scenario, "the loader did not fall back to STOCK")
            require(words[8] == 3, scenario, f"expected exactly 3 open attempts, saw {words[8]}")
        elif scenario == 5:
            # No notice: the legacy loader path is unchanged and still attempts a load.
            require(words[8] == 1, scenario, f"expected one legacy open attempt, saw {words[8]}")
        elif scenario == 6:
            require(words[8:17] == [1, 0, 0, 1, 1, 0, 1, 0, 1] and words[18] == 1, scenario,
                    f"unexpected transition results {words[8:19]}")
            require(case["order"] == "bibcb", scenario,
                    f"unexpected cache maintenance order {case['order']!r}")
        elif scenario == 7:
            require(words[8:16] == [0, 0, 0, 0, 0, 1, 1, 0], scenario,
                    f"unexpected geometry results {words[8:16]}")
        elif scenario == 8:
            # Production path, cold boot: the shipped probe reads the stock words
            # and admits the loader, which then performs its single open attempt.
            require(words[3] == 0 and words[4] == 0, scenario,
                    f"probe recorded entry/reset {words[3]}/{words[4]}")
            require(words[6] == 1, scenario, "a normal cold boot was held in STOCK")
            require(words[8] == 1, scenario, f"expected one loader open, saw {words[8]}")
            require(words[11] == 0x01000001 and words[12] == 0, scenario,
                    f"probe read factor/word {words[11]:#x}/{words[12]:#x}")
        elif scenario == 9:
            # A recognised power-on factor that is not the stock default.
            require(words[8] == 0, scenario, f"unproven entry opened the card {words[8]} times")
            require(words[3] == 3 and words[2] == 15 and words[6] == 0, scenario,
                    "the probe did not hold STOCK for an unproven entry")
        elif scenario == 10:
            # A low table factor (0x1506) is not evidence of a normal boot either.
            require(words[8] == 0, scenario, f"unproven entry opened the card {words[8]} times")
            require(words[3] == 3 and words[2] == 15, scenario,
                    "the probe did not hold STOCK for a low table factor")
        elif scenario == 11:
            require(words[8] == 0, scenario, f"watchdog reset opened the card {words[8]} times")
            require(words[2] == 2 and words[4] == 1, scenario,
                    "the probe did not map the watchdog bit to the watchdog hold")
        elif scenario in (12, 13, 14):
            # This software never asserts a cold start for an abnormal word: the NMI
            # bit, the fatal-system-error bit and an unnamed bit all hold STOCK.
            require(words[8] == 0, scenario, f"abnormal reset opened the card {words[8]} times")
            require(words[2] == 3 and words[4] == 2, scenario,
                    "the probe did not hold STOCK with the unknown-reset reason")
            require(words[6] == 0, scenario, "add-ons stayed armed after an abnormal reset")
        elif scenario == 15:
            # The factor is published only after the first notice.
            require(words[8] == 0, scenario, f"late entry opened the card {words[8]} times")
            require(words[3] == 3 and words[2] == 15, scenario,
                    "a late unproven entry did not hold STOCK")
        else:
            # 16/17: only-tighten. An abnormal reset reported after an armed cold
            # notice must hold STOCK and must never be relaxed back to COLD.
            expected_reset, expected_reason = (1, 2) if scenario == 16 else (2, 3)
            require(words[8] == 0, scenario, f"late abnormal reset opened the card {words[8]} times")
            require(words[13] == 0, scenario, "recheck reported the record as still armed")
            require(words[4] == expected_reset and words[2] == expected_reason, scenario,
                    f"recheck recorded reset/reason {words[4]}/{words[2]}")
            require(words[6] == 0, scenario, "add-ons stayed armed after a late abnormal reset")
            require(words[14] == expected_reset and words[15] == expected_reason, scenario,
                    "a later recheck rewrote the recorded cause")
        cases.append(dict(name=f"scenario-{scenario}", **case))
    report = dict(scope="Production Stage1 loader gate, boot policy and frame buffer guard executed "
                       "as MN103 target code with synthetic entry/reset/geometry inputs.",
                  physical_camera_test=False, installable=False, camera_ready=False,
                  cpu_source_revision=REVISION, cases=cases,
                  models=["SD card contents and file open results",
                          "producer completion and physical cache lines (host callbacks record the "
                          "requested order only)",
                          "the two stock boot words (0x60523a04, 0x8900) are preset memory in the "
                          "emulator: the mapping is shipped code, the camera values are not"],
                  not_proven=["whether the stock boot path publishes the power-on factor before "
                              "the first FILEFGND tick on hardware",
                              "whether the 0x8900 status word latches a reset cause across a "
                              "watchdog reset on hardware",
                              "physical cache/DMA coherency and line granularity",
                              "power-loss behaviour of any persisted counter"],
                  source_sha256={str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
                                 for p in [ROOT / "tests/fixtures/w5_guard_target.c",
                                           ROOT / "tests/fixtures/w5_guard_probe.c",
                                           ROOT / "firmware/core/stage1.c",
                                           ROOT / "firmware/core/ui_owner.c",
                                           ROOT / "firmware/core/ui_art_bank.c",
                                           ROOT / "firmware/core/ui_stat.c",
                                           ROOT / "firmware/core/bootstrap.c",
                                           ROOT / "firmware/core/boot_policy.c",
                                           ROOT / "firmware/core/boot_status.c",
                                           ROOT / "firmware/core/dma_guard.c",
                                           Path(__file__)]})
    (out / "verification.json").write_text(json.dumps(report, indent=2) + "\n")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(verify(args.out)["cases"], indent=2))
