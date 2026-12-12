"""Prepare a local research card directory for the native core (no device I/O).

Kept as the LUT/MONO entry point used by `tools/verify_native_core.py` and the
documented reproduction commands. The card layout, validation and atomic publish
now live in `ep5studio/native_card.py`; Film cards are produced by
`tools/build_native_card.py` so the grain-only build entry stays mandatory.
"""
import argparse
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from ep5studio.native_card import (  # noqa: F401  (re-exported for existing callers)
    ARENA_BYTES,ASSET_ARENA,MODES,Entry,header,publish_lut_card,validate_core,validate_plugin)
from ep5studio.wire import unpack_lut
from tools.compile_lut import warm_negative

CARD_MODES=('lut','mono','lut-mono','mono-lut','off')


def prepare(core,lut,mono,out,*,mode='lut',asset=None,cube=None,side=17):
    if mode not in CARD_MODES or side not in (17,33) or (asset is not None and cube is not None):
        raise ValueError('invalid mode/table options')
    if asset is not None:
        number,table=unpack_lut(Path(asset).read_bytes())
        if number!=1:raise ValueError('L0000001.LUT requires asset number 1')
    elif cube is not None:
        from ep5studio.cube import compile_rgb_grid,parse_cube
        table=compile_rgb_grid(parse_cube(Path(cube).read_bytes()),side)
    else:
        if side!=17:raise ValueError('33-point output requires --cube or --asset')
        table=warm_negative()
    return publish_lut_card(Path(out),core=Path(core).read_bytes(),lut=Path(lut).read_bytes(),
        mono=Path(mono).read_bytes(),table=table,mode=mode,
        purpose='E-P5 原生基座 LUT 卡目录（17³/33³ EP5LUT01 + 可选去色插件）。')


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('core','lut','mono','out'):p.add_argument('--'+name,type=Path,required=True)
    p.add_argument('--mode',choices=CARD_MODES,default='lut');p.add_argument('--side',type=int,choices=(17,33),default=17)
    source=p.add_mutually_exclusive_group();source.add_argument('--asset',type=Path);source.add_argument('--cube',type=Path)
    a=p.parse_args();print(json.dumps(prepare(a.core,a.lut,a.mono,a.out,mode=a.mode,side=a.side,asset=a.asset,cube=a.cube),indent=2))
