"""Archive native integration evidence and local card directories (not an updater)."""
import argparse
import hashlib
import json
from pathlib import Path
from zipfile import ZipFile,ZipInfo,ZIP_DEFLATED

ROOT=Path(__file__).resolve().parents[1]


def package(build,card33_report,out):
    build,card33_report,out=map(Path,(build,card33_report,out))
    if out.exists():raise FileExistsError(out)
    fast=json.loads((build/'verification.json').read_text())
    full=json.loads((build/'verification-full.json').read_text())
    large=json.loads(card33_report.read_text())
    if ({x['scenario'] for x in fast['cases']}!={1,2,3,4,5,6} or len(full['cases'])!=1 or
            full['cases'][0]['scenario']!=0 or full['cases'][0]['codecs']!=3 or
            full['cases'][0]['frees']!=1 or full['card']['mode']!='lut' or large['lut_side']!=33 or
            full['core']['sha256']!=fast['core']['sha256']):
        raise ValueError('incomplete native evidence')
    files={}
    def add(name,path):
        data=Path(path).read_bytes()
        if name in files and files[name]!=data:raise ValueError('conflicting archive member: '+name)
        files[name]=data
    for report in (fast,full,large):
        if report['installable'] is not False or report['physical_camera_test'] is not False:
            raise ValueError('expected explicitly offline report')
    for report in (fast,full):
        for record in (report,report['stage1'],report['core']):
            for name,digest in record['source_sha256'].items():
                data=(ROOT/name).read_bytes()
                if hashlib.sha256(data).hexdigest()!=digest:raise ValueError('stale verification: '+name)
                files['source/'+name]=data
    for name,digest in large['source_sha256'].items():
        if hashlib.sha256((ROOT/name).read_bytes()).hexdigest()!=digest:raise ValueError('stale 33-point verification')
        add('source/'+name,ROOT/name)
    for path,digest in ((build/'stage1/stage1.bin',fast['stage1']['stage1_sha256']),
                        (build/'core/CORE.BIN',fast['core']['sha256'])):
        if hashlib.sha256(path.read_bytes()).hexdigest()!=digest:raise ValueError('changed native binary')
    add('native/Stage1.research.bin',build/'stage1/stage1.bin')
    add('native/patch-manifest.json',build/'stage1/manifest.json')
    add('native/core-build.json',build/'core/manifest.json')
    add('native/plugin-builds.json',build/'plugin-builds.json')
    for key,dirname in (('lut','card-lut'),('lut-mono','card-lut-mono'),('33-lut-mono','card-33')):
        directory=build/dirname
        report=json.loads((directory/'manifest.json').read_text())
        hashes=large['card_sha256'] if key=='33-lut-mono' else (full if key=='lut' else fast)['card']['files']
        for name,digest in hashes.items():
            path=directory/'EP5MODS'/name
            if hashlib.sha256(path.read_bytes()).hexdigest()!=digest:raise ValueError('changed prepared card: '+name)
            add('cards/'+key+'/EP5MODS/'+name,path)
        for name in ('manifest.json','SHA256SUMS','先读.txt'):add('cards/'+key+'/'+name,directory/name)
    for name,path in (('native-fast.json',build/'verification.json'),('native-full.json',build/'verification-full.json'),
                      ('card-33.json',card33_report),('regression.json',build.parent/'regression.json'),
                      ('regression.log',build.parent/'native-regression-final.log'),
                      ('raw-io.json',build.parent/'raw-io-v2.json')):
        add('verification/'+name,path)
    for path,key in ((build.parent/'raw-io-v2.json','sources_sha256'),(build.parent/'regression.json','source_sha256')):
        checked=json.loads(path.read_text())
        for name,digest in checked[key].items():
            if hashlib.sha256((ROOT/name).read_bytes()).hexdigest()!=digest:raise ValueError('stale supporting evidence: '+name)
            add('source/'+name,ROOT/name)
    for name in ('tools/prepare_native_core_card.py','tools/verify_native_card.py','tools/package_native_core.py',
                 'tests/test_native_core.py','tests/test_native_core_card.py','tests/test_core_bootstrap.py',
                 'tests/test_core_startup.py','tests/fixtures/core_bootstrap_host.c','tests/fixtures/core_startup_host.c',
                 'docs/NATIVE_CORE_INTEGRATION.md','docs/LUMINOL_PARITY.md','docs/CORE_PLUGIN_ARCHITECTURE.md',
                 'plugins/lut/plugin.c','plugins/lut/lut_plugin.h','plugins/mono/plugin.c','tools/build_plugin.py',
                 'tools/check_mn103_lut.py','tools/compile_lut.py','tools/build_native_core_trial.py',
                 'tools/film_update.py','tools/inspect_ep5.py','docs/UPDATE_LED.md',
                 'docs/NATIVE_CORE_TRIAL.txt','ep5studio/wire.py','ep5studio/project.py','ep5studio/cube.py',
                 'tests/fixtures/module_manager_host.c'):
        add('source/'+name,ROOT/name)
    files['先读.txt']=(
        'E-P5 原生基座集成研究包 · 2026-12-08\n\n'
        '包含生产 Stage1、卡上 CORE.BIN、独立 LUT/去色插件、卡目录和复跑证据。\n'
        '真实 MN103 模型已执行原厂入口与全幅彩色 LUT；SD、ISP、调度和编码器仍有显式模型。\n'
        '本包没有升级容器，不能直接安装，CORE.BIN 和 Stage1.research.bin 均不能当作相机升级文件。\n'
        '机身代码驻留、实际缓存/ISP格式、成片、正常退出和恢复尚未验收。\n\n'
        'cards/lut：默认彩色 17³ LUT；cards/lut-mono：相同 LUT 后去色；cards/33-lut-mono：33³加载样例。\n'
        'LIST.TXT 决定业务插件和顺序。当前只支持关机换文件、普通针孔 I 和全尺寸4:3路径。\n'
        '不支持真实热换卡、机内选表、取景或核心热替换。\n'
        '在现有 ep5-fw-reverse 仓库和固定 MN103 工具链/CPU模型中重现；个人 .cube 导入另需 NumPy。\n'
        '详见 source/docs/NATIVE_CORE_INTEGRATION.md。所有报告 installable=false、physical_camera_test=false。\n'
    ).encode('utf-8')
    files['SHA256SUMS']=''.join(f'{hashlib.sha256(data).hexdigest()}  {name}\n' for name,data in sorted(files.items())).encode('utf-8')
    out.parent.mkdir(parents=True,exist_ok=True)
    with out.open('xb') as stream:
        with ZipFile(stream,'w',ZIP_DEFLATED) as archive:
            for name,data in sorted(files.items()):
                info=ZipInfo(name,(2026,12,8,0,0,0));info.compress_type=ZIP_DEFLATED
                archive.writestr(info,data)
    with ZipFile(out) as archive:
        if archive.testzip():raise ValueError('corrupt ZIP')
        for name,data in files.items():
            if archive.read(name)!=data:raise ValueError('ZIP readback mismatch')
    digest=hashlib.sha256(out.read_bytes()).hexdigest()
    out.with_suffix(out.suffix+'.sha256').write_text(digest+'  '+out.name+'\n',encoding='ascii')
    return dict(path=str(out),bytes=out.stat().st_size,sha256=digest,members=len(files),installable=False)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('build','card33-report','out'):p.add_argument('--'+name,type=Path,required=True)
    a=p.parse_args();print(json.dumps(package(a.build,a.card33_report,a.out),indent=2))
