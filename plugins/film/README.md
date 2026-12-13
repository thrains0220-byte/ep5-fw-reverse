# Film E5P1 variants

## Default deployable variant

Build the grain-only plugin into the frozen 3 KiB `.CFG` module arena:

```sh
python3 plugins/film/build_variant.py --variant grain \
  --out build/parity-w3/variants/FILM_GRAIN.ep5p
```

`grain_plugin.c` enables both `EP5_FILM_PLUGIN_GRAIN_ONLY` and
`EP5_FILM_FX_GRAIN_ONLY`. The build uses function/data sections and linker GC,
then the frozen `tools.build_plugin.package_elf` E5P1 CRC/layout oracle. The
script fails if the complete package exceeds 3072 bytes.

The deployable package contains the 64-byte E5P1 header, initialized image,
BSS requirement, relocation table and CRCs. Grain-only accepts only grain and
`amount_q8`; nonzero halation, bloom or clarity returns `EP5_CORE_UNSUPPORTED`.
Any nonzero scratch request is rejected.

## Future full spatial variant

The complete spatial implementation remains buildable for comparison and
future arena work:

```sh
python3 plugins/film/build_variant.py --variant full \
  --out build/parity-w3/variants/FILM_FULL_FUTURE.ep5p
```

This package is marked `deployable=false` and `non-deployable/future`. It must
not be placed in the default card package while the `.CFG` arena remains 3 KiB.

## Target verification

With the pinned read-only MN103 toolchain linked at `toolchains/mn103` and the
pinned CPU emulator linked at `external/em10-fw`:

```sh
python3 plugins/film/verify_target.py --out build/parity-w3/grain-target
```

The test loads the actual E5P1 through the frozen loader/module manager in a
3072-byte arena at two synthetic bases, processes grain, stops, reloads with a
new owner, processes again, and stops. It also checks spatial-config rejection
and all-off bypass. It does not access or prove camera hardware.
