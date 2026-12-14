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
from tools import stock_identity

CARD_FILE='DCOLYMP/E1089999.BIN'
ADDRESSES={address for address,_,_ in stock_identity.PATCH_SITES}
UI_BASE=0x7e120080
UI_LIMIT=0x7e128000
STAGE1_BASE=0x7e128010


def compose(stock,overlay,stage1_bytes,ui_bytes,profile):
    """Rebuild the delivered MAIN overlay from stock plus its declared regions.

    Every byte of the overlay must be explained: the ten stock patch sites (the
    W6 profile set plus the W13 camera-UI key/render hook sites), the Stage1
    window and - since W11 - the camera-UI static region. Nothing else may
    differ, so a container can never carry an undeclared edit.
    """
    if len(profile['edits'])!=len(ADDRESSES) or {int(e['address'],16) for e in profile['edits']}!=ADDRESSES:
        raise ValueError('unexpected native patch set')
    regions={int(r['address'],16) for r in profile['regions']}
    if regions!={STAGE1_BASE,UI_BASE}:
        raise ValueError('unexpected native static regions: %s' % sorted(hex(r) for r in regions))
    edits=[(int(e['address'],16)-CPU_BASE,bytes.fromhex(e['before']),bytes.fromhex(e['after']))
           for e in profile['edits']]
    # Both static regions live in freshly erased flash, so their "before" bytes
    # are the erased run itself.
    edits.append((UI_BASE-CPU_BASE,b'\xff'*len(ui_bytes),ui_bytes))
    edits.append((STAGE1_BASE-CPU_BASE,b'\xff'*len(stage1_bytes),stage1_bytes))
    expected=bytearray(stock)
    for offset,before,after in edits:
        if expected[offset:offset+len(before)]!=before:raise ValueError('original patch bytes differ')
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
    candidate=build_update(stock,edits)
    parsed=oly_container.parse(candidate)
    if (bytes(parsed[0].payload)!=overlay or parsed[1:]!=blocks[1:] or
            oly_container.reconstruct(parsed)!=candidate or len(candidate)!=44826624):
        raise ValueError('independent container roundtrip/block isolation failed')
    card=build_path/'card-lut/EP5MODS'
    for name,digest in full['card']['files'].items():
        if hashlib.sha256((card/name).read_bytes()).hexdigest()!=digest:raise ValueError('changed default card')
    digest=hashlib.sha256(candidate).hexdigest()
    note=(
        'E-P5 1.8 Core + Plugins · EXPERIMENTAL，未上机验证\n\n'
        '本文件是可由原厂格式解析的实验升级容器，不是已确认可正常启动/成片的稳定固件。\n'
        '仅用于 Olympus PEN E-P5 1.8；尚无本版本的机身启动、缓存、ISP格式、成片或恢复实测。\n'
        '首次安装仍有无法启动的风险；官方恢复文件只在机身仍可进入SD更新入口时有效，不能保证救砖。\n\n'
        f'{CARD_FILE}：44,826,624 字节\nSHA-256：{digest}\n'
        '包内 DCOLYMP 与 EP5MODS 是两类文件：前者安装 Stage1，后者是每次开机读取的核心和插件。\n'
        '使用独立备份卡，先备份照片；两文件夹均保留在卡根目录。原厂恢复包须放另一张卡，不能混放。\n'
        '核对卡上升级文件SHA-256，再使用仓库已核对的 E-P5 SD 更新方式。READ-SD-UPDATE.txt 附原有说明；其中RC2实拍只证明历史包，不能当成本版验证。\n'
        '本版把相机 UI 模块静态写入 MAIN 覆盖镜像 (0x7e120080-0x7e128000, 32,640 B 区域)，'
        'BSS 4,080 B 由模块入口清零，不从卡上流式装载。随包核心发布 EP5_CORE_CAMERA_UI，'
        'Stage1 在文件任务里启动静态 UI 入口；W13 另把原厂按键分发点 0x7eab7b61 与 '
        'Disp_LayerCustom 0x7e34e5ee 接到 UI owner，未接管的事件和绘制一律按原样回原厂。\n'
        '仍缺已证明的原厂 OSD 字体/缓冲 surface 提供者，随包镜像没有 surface，'
        '因此真机目前看不到这个菜单，按键也按设计保持原厂语义；这不是已可用的机内 UI。\n'
        '正常启动后默认名单加载 LUT.E5P 和 Warm Negative 17³ 色表；它是未按本机校色的原创测试风格。\n'
        '当前入口：ART 针孔 I、对比度0、4:3、最大尺寸JPEG/RAW+JPEG、ISO200基线、处理阶段0。\n'
        '高处理阶段、其它ART/画幅/输出类型均旁路原厂；不能把所有无效果情况当作加载成功。\n'
        '当前没有加载完成提示、机内选表或取景调色；文件载入未完成时拍摄会走原厂路径。\n'
        '更换插件/LUT前关机；名单由 EP5MODS/LIST.TXT 决定，清空名单关闭业务插件。\n'
        '未来核心和插件更新只需换对应卡文件；本版不支持热换卡或热替换核心。\n'
        '若要停用卡上核心，关机后移走 EP5MODS；这仍保留最小Stage1。恢复官方固件须用单独恢复包。\n'
        '逐项检查主JPEG、同号ORF、关闭效果、正常退出及恢复后，才能判定机身可用。\n'
    ).encode('utf-8')
    trial_files={CARD_FILE:candidate,'READ-ME.txt':note,
        'READ-SD-UPDATE.txt':(ROOT/'docs/NATIVE_CORE_TRIAL.txt').read_bytes(),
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
    recovery_note=('E-P5 官方1.8原样恢复，须单独用卡。\n'
        '只在机身仍可进入原厂SD更新入口时有效，不保证恢复无法启动的机身。\n'
        f'{CARD_FILE}：44,826,624 字节\nSHA-256：{STOCK_SHA256}\n').encode('utf-8')
    out.mkdir(parents=True,exist_ok=False)
    trial=archive(out/'E-P5-1.8-Core-Plugins-EXPERIMENTAL.zip',trial_files)
    recovery=archive(out/'E-P5-1.8-STOCK-RECOVERY.zip',
        {CARD_FILE:stock,'READ-ME.txt':recovery_note,'READ-SD-UPDATE.txt':(ROOT/'docs/NATIVE_CORE_TRIAL.txt').read_bytes()})
    result={'trial_only':True,'camera_ready':False,'physical_camera_test':False,'container_valid':True,
            'firmware_sha256':digest,'stock_sha256':STOCK_SHA256,'stage1_sha256':profile['stage1_sha256'],
            'ui_region':dict(base=profile['ui']['base'],limit=profile['ui']['limit'],
                memory_bytes=profile['ui']['memory_bytes'],bin_sha256=profile['ui']['bin_sha256'],
                static_in_image=True,active=True,
                activation='W12: the packaged core publishes EP5_CORE_CAMERA_UI and Stage1 starts the static entry on the file task',
                visible=False,
                visible_blocker='W18 wires the ART-row bridge into the delivered image (publish slot 58 + repoint the runtime bank entry). Whether an on-screen ART view re-reads slot 58 after that publish is not proven, so the pack cannot claim the rows are drawn until a camera test; every precondition failure keeps the stock ART page and stock keys'),
            'core_sha256':full['core']['sha256'],'changed_blocks':['MAIN'],'unchanged_blocks':[1,2,3],
            'decoded_main_matches_cpu_test':True,'archives':[trial,recovery]}
    (out/'manifest.json').write_text(json.dumps(result,indent=2)+'\n')
    for record in (trial,recovery):(out/(record['name']+'.sha256')).write_text(record['sha256']+'  '+record['name']+'\n',encoding='ascii')
    return result


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('stock','build','out'):p.add_argument('--'+name,type=Path,required=True)
    p.add_argument('--source-archive',type=Path)
    a=p.parse_args();print(json.dumps(build(a.stock,a.build,a.out,a.source_archive),indent=2))
