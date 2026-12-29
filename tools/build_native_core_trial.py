"""Build a local, explicitly unverified E-P5 Stage1 trial and separate recovery."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
from zipfile import ZipFile,ZipInfo,ZIP_DEFLATED

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from tools.film_update import build_update,_check_helper
from tools.inspect_ep5 import CPU_BASE,STOCK_SHA256,check_stock
from tools import card_docs, stock_identity, setup_menu_hook

CARD_FILE='DCOLYMP/E1089999.BIN'
ADDRESSES={address for address,_,_ in stock_identity.PATCH_SITES} | set(setup_menu_hook.main_edit_addresses()) | {address for address,_,_ in stock_identity.QLUT_SITES}
UI_BASE=0x7e120080
UI_LIMIT=0x7e128000
STAGE1_BASE=0x7e128010
SETUP_CAVE_BASE=setup_menu_hook.CAVE_BASE


def compose(stock,overlay,stage1_bytes,ui_bytes,profile):
    """Rebuild the delivered MAIN overlay from stock plus its declared regions.

    Every byte of the overlay must be explained: the nine code patch sites, the
    seven Ticket-06 Setup data edits, the Stage1 window, the W11 camera-UI
    static region and the Ticket-06 Setup cave in the UI tail. Nothing else may
    differ, so a container can never carry an undeclared edit.
    """
    if len(profile['edits'])!=len(ADDRESSES) or {int(e['address'],16) for e in profile['edits']}!=ADDRESSES:
        raise ValueError('unexpected native patch set')
    expected_regions={STAGE1_BASE,UI_BASE,SETUP_CAVE_BASE}
    regions={int(r['address'],16) for r in profile['regions']}
    if regions!=expected_regions:
        raise ValueError('unexpected native static regions: %s' % sorted(hex(r) for r in regions))
    edits=[(int(e['address'],16)-CPU_BASE,bytes.fromhex(e['before']),bytes.fromhex(e['after']))
           for e in profile['edits']]
    for r in profile['regions']:
        address=int(r['address'],16)
        before=bytes.fromhex(r['before']); after=bytes.fromhex(r['after'])
        if address==UI_BASE:
            if after!=ui_bytes: raise ValueError('UI static region differs from ui-static.bin')
        elif address==STAGE1_BASE:
            if after!=stage1_bytes: raise ValueError('Stage1 region differs from stage1.bin')
        elif address==SETUP_CAVE_BASE:
            if not after: raise ValueError('empty Setup cave region')
        edits.append((address-CPU_BASE,before,after))
    expected=bytearray(stock)
    for offset,before,after in sorted(edits,key=lambda e:e[0]):
        if offset<0 or offset+len(before)>len(stock): raise ValueError('edit outside MAIN')
        if expected[offset:offset+len(before)]!=before:raise ValueError('original patch bytes differ at %#x'%(CPU_BASE+offset))
        expected[offset:offset+len(before)]=after
    if bytes(expected)!=overlay:raise ValueError('overlay contains undeclared changes')
    return edits


def archive(path,files):
    contents=dict(files)
    contents['SHA256SUMS']=''.join(f'{hashlib.sha256(data).hexdigest()}  {name}\n' for name,data in sorted(contents.items())).encode('utf-8')
    with ZipFile(path,'x',ZIP_DEFLATED) as z:
        for name,data in sorted(contents.items()):
            info=ZipInfo(name,(2026,12,8,0,0,0));info.compress_type=ZIP_DEFLATED;z.writestr(info,data)
    with ZipFile(path) as z:
        if z.testzip():raise ValueError('archive CRC failed')
        for name,data in contents.items():
            if z.read(name)!=data:raise ValueError('archive readback failed')
    return {'name':path.name,'bytes':path.stat().st_size,'sha256':hashlib.sha256(path.read_bytes()).hexdigest()}


def build(stock_path,build_path,out,source_archive=None):
    stock_path,build_path,out=map(Path,(stock_path,build_path,out))
    if out.exists():raise FileExistsError(out)
    fast=json.loads((build_path/'verification.json').read_text())
    full=json.loads((build_path/'verification-full.json').read_text())
    if ({x['scenario'] for x in fast['cases']}!={1,2,3,4,5,6} or len(full['cases'])!=1 or
            full['cases'][0]['scenario']!=0 or full['cases'][0]['codecs']!=3 or full['cases'][0]['frees']!=1 or
            full['card']['mode']!='lut' or full['physical_camera_test'] is not False or
            full['core']['sha256']!=fast['core']['sha256']):
        raise ValueError('complete current offline proof is required')
    for report in (fast,full):
        for section in (report,report['stage1'],report['core']):
            for name,digest in section['source_sha256'].items():
                if hashlib.sha256((ROOT/name).read_bytes()).hexdigest()!=digest:raise ValueError('stale proof: '+name)
    stock=stock_path.read_bytes();check_stock(stock);_check_helper()
    from external.oly_fw_analysis.tools import oly_container
    blocks=oly_container.parse(stock)
    main=bytes(blocks[0].payload)
    # Same exact-identity gate as the core build: whole-image SHA-256, profile and
    # every patch point, checked on the decoded MAIN before any overlay is used.
    stock_identity.verify(main)
    overlay=(build_path/'stage1/MAIN.overlay.bin').read_bytes()
    stage1=(build_path/'stage1/stage1.bin').read_bytes();profile=fast['stage1']
    ui_bytes=(build_path/'stage1/ui-static/ui-static.bin').read_bytes()
    if (hashlib.sha256(main).hexdigest()!=profile['main_sha256'] or
        hashlib.sha256(overlay).hexdigest()!=profile['overlay_sha256'] or
        hashlib.sha256(stage1).hexdigest()!=profile['stage1_sha256'] or
        hashlib.sha256(ui_bytes).hexdigest()!=profile['ui']['bin_sha256'] or
        full['stage1']['overlay_sha256']!=profile['overlay_sha256']):raise ValueError('changed native overlay')
    if (int(profile['ui']['base'],16)!=UI_BASE or int(profile['ui']['limit'],16)!=UI_LIMIT or
        profile['ui']['memory_bytes']>UI_LIMIT-UI_BASE):raise ValueError('changed UI region contract')
    edits=compose(main,overlay,stage1,ui_bytes,profile)
    language_edits,language_report=setup_menu_hook.language_edits(bytes(blocks[1].payload))
    if profile.get('setup_hook',{}).get('language')!=language_report:
        raise ValueError('Setup language plan differs from the stage1 manifest')
    candidate=build_update(stock,edits,language_edits=language_edits)
    parsed=oly_container.parse(candidate)
    from tools.film_update import _edited_payload
    expected_lang=bytes(_edited_payload(blocks[1].payload,language_edits))
    if (bytes(parsed[0].payload)!=overlay or bytes(parsed[1].payload)!=expected_lang or
            parsed[2:]!=blocks[2:] or
            any(block.header[:28] != block.trailer[:28] for block in parsed) or
            oly_container.reconstruct(parsed)!=candidate or len(candidate)!=44826624):
        raise ValueError('independent container roundtrip/block isolation failed')
    card=build_path/'card-lut/EP5MODS'
    for name,digest in full['card']['files'].items():
        if hashlib.sha256((card/name).read_bytes()).hexdigest()!=digest:raise ValueError('changed default card')
    digest=hashlib.sha256(candidate).hexdigest()
    note=card_docs.container_read_me(digest)
    trial_files={CARD_FILE:candidate,'READ-ME.txt':note,
        'READ-SD-UPDATE.txt':card_docs.read_sd_update(),
        'verification/native-fast.json':(build_path/'verification.json').read_bytes(),
        'verification/native-full.json':(build_path/'verification-full.json').read_bytes(),
        'verification/stage1.json':(build_path/'stage1/manifest.json').read_bytes()}
    for name in full['card']['files']:trial_files['EP5MODS/'+name]=(card/name).read_bytes()
    if source_archive is not None:
        source_archive=Path(source_archive)
        with ZipFile(source_archive) as z:
            if z.testzip() or z.read('verification/native-full.json')!=(build_path/'verification-full.json').read_bytes():
                raise ValueError('source archive differs from the tested runtime')
        trial_files['SOURCE-NATIVE.zip']=source_archive.read_bytes()
    out.mkdir(parents=True,exist_ok=False)
    trial=archive(out/'E-P5-1.8-Core-Plugins-EXPERIMENTAL.zip',trial_files)
    recovery=archive(out/'E-P5-1.8-STOCK-RECOVERY.zip',
        {CARD_FILE:stock,'READ-ME.txt':card_docs.container_read_me(STOCK_SHA256,recovery=True),'READ-SD-UPDATE.txt':card_docs.recovery_steps()})
    result={'trial_only':True,'camera_ready':False,'physical_camera_test':False,'container_valid':True,
            'firmware_sha256':digest,'stock_sha256':STOCK_SHA256,'stage1_sha256':profile['stage1_sha256'],
            'ui_region':dict(base=profile['ui']['base'],limit=profile['ui']['limit'],
                memory_bytes=profile['ui']['memory_bytes'],bin_sha256=profile['ui']['bin_sha256'],
                static_in_image=True,active=True,
                activation='W12: the packaged core publishes EP5_CORE_CAMERA_UI and Stage1 starts the static entry on the file task',
                visible=False,
                visible_blocker='W19: Stage1 repoints the language-bank entries of the five stock ART row ids at our labels and the UI service publishes its own five-row page to slot 58 once at start; no camera has shown yet that the stock ART list reads either, so the pack cannot claim the rows are drawn. C:\\EP5UI.STAT carries three fixed hex lines (C/U/Q) written from the FILEFGND tick for the next trial'),
            'core_sha256':full['core']['sha256'],'changed_blocks':['MAIN','LANGUAGE01'],'unchanged_blocks':[2,3],'setup_language':language_report,
            'decoded_main_matches_cpu_test':True,'archives':[trial,recovery]}
    (out/'manifest.json').write_text(json.dumps(result,indent=2)+'\n')
    for record in (trial,recovery):(out/(record['name']+'.sha256')).write_text(record['sha256']+'  '+record['name']+'\n',encoding='ascii')
    return result


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('stock','build','out'):p.add_argument('--'+name,type=Path,required=True)
    p.add_argument('--source-archive',type=Path)
    a=p.parse_args();print(json.dumps(build(a.stock,a.build,a.out,a.source_archive),indent=2))
