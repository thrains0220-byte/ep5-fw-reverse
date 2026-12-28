# Provenance and licence boundary (tools/ep5-emu)

This directory is an independent, self-contained POC owned by Track 3.

## What was used as reference

- **`flatpanda/om-emu` (MIT), commit `4b24000b0a17fde4a810952c3de4fd1ec046a77d`**
  - Used as the architectural/module-boundary reference: `fw/olyfw.mjs` (container reader concept),
    `core/mem.mjs` / `machine.mjs` (address map and access rules), `core/cpu.mjs` (MN103 decoder),
    `dev/vsc.mjs` / `dev/engine.mjs` (display stub boundary), `fw/sections.mjs` (erased region concept).
  - **`ep5emu/cpu.py` is a Python port/adaptation of `emu/src/core/cpu.mjs` (MIT), not merely a
    semantic cross-check.** Its `insn_length`, `saved_regs`, `condition`, `_bit_op`, `step` decode
    structure and opcode semantics closely follow that upstream source. Copyright (c) 2026
    flatpanda; the MIT licence text and copyright notice are reproduced in
    [`LICENSE-OM-EMU`](LICENSE-OM-EMU). The repository checkout at that commit contains no standalone
    LICENSE file in its git tree, so the licence text is included here based on the project's
    2026-12-29 Q6=A decision and upstream repository licence metadata.
  - No upstream JavaScript file is vendored or executed by `tools/ep5-emu/`; only the Python
    adaptation is present.
- **`fishcu/oly_fw_analysis` / `oly_container` (Apache-2.0)**
  - Used as a documented cross-check for the Olympus OE container format (16-byte permutation +
    `^0xFF`, additive `u32` checksum). `ep5emu/loader.py` is an original Python implementation of
    those format facts; no Apache-2.0 source file is copied into this repository by this task.
- **`cmdada/em10-fw` (GPL-3.0)**
  - Treated strictly as a **technical/architectural document reference only**, as required by the
    2026-12-29 decision Q6=A.
  - **No GPL-3.0 source, generated ISA table, binary, or derivative implementation is copied,
    linked, vendored, or imported into `tools/ep5-emu/`.**
  - In particular, the repository's existing `tools/native_probe.py` harness links the pinned
    GPL-3.0 CPU from `external/em10-fw`; `tools/ep5-emu/` deliberately does **not** call
    `build_probe()`, does not import `tools/native_probe.py`, and does not reuse that CPU source.
    This keeps the new tool directory free of GPL-3.0 obligations and compatible with a clean
    MIT-style implementation.
- **Local E-P5 1.8 official image** (`OLY_E_108_1800_0000_0000.BIN`, container SHA-256
  `cc59a4e13b3bf6c46405bd396975cb9c93a7634b7a4a36822259b1fc498b5cfd`, MAIN SHA-256
  `dfe255e4d5a43329712c1fdfd6861ee1f3ef54a268b6096628bf045d8cc590df`)
  - Read-only local input. Neither the container, decoded blocks, nor trace dumps are committed;
    `tools/ep5-emu/.gitignore` uses case-insensitive character classes (`*.[Bb][Ii][Nn]`,
    `*.[Rr][Oo][Mm]`, `*.[Tt][Rr][Aa][Cc][Ee].[Jj][Ss][Oo][Nn]`, `*.[Tt][Rr][Aa][Cc][Ee].[Tt][Xx][Tt]`)
    and also lists bare `trace.json` / `trace.txt`, plus `unpacked/`, `out/`, `traces/`; tested with
    real `git check-ignore --no-index`.

## Existing repository assets checked

- `tools/` in this worktree: no MN103 CPU or OE parser is tracked here; existing `tools/ep5_disasm.py`
  expects an external decoded image and `tools/native_probe.py` depends on the GPL-3.0
  `external/em10-fw`.
- Sibling/local research assets on this machine (not committed): `external/oly_fw_analysis`
  (Apache-2.0 parser) and a local `om-emu-full` clone (MIT) were read only as cross-checks.
- Toolchains used during verification: Python 3.11.9 (Windows host), Node v24.14.0 (upstream JS
  reference only, not a runtime dependency of this POC), WSL Python/cc and the local
  `mn10300-elf-objdump` (disassembly verification only).

No firmware was flashed, no camera was contacted, and no network push/PR was performed.
