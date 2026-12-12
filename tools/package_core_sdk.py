"""Package the verified offline core SDK and independent plugins; no update BIN."""
import argparse
import hashlib
import json
from pathlib import Path
from zipfile import ZipFile,ZipInfo,ZIP_DEFLATED

ROOT=Path(__file__).resolve().parents[1]


def package(report_path,out):
    report_path=Path(report_path).resolve();out=Path(out).resolve()
    report=json.loads(report_path.read_text(encoding='utf-8'))
    if report.get('installable') is not False or report.get('physical_camera_test') is not False:
        raise ValueError('expected explicitly offline verification')
    if len(report['cases'])!=64 or len(report['malformed_cases'])!=25:
        raise ValueError('incomplete core verification cases')
    files={}
    for name,digest in report['dependencies_sha256'].items():
        data=(ROOT/name).read_bytes()
        if hashlib.sha256(data).hexdigest()!=digest:raise ValueError(f'stale verification: {name}')
        files[name]=data
    for entry in report['plugins']:
        path=Path(entry['package'])
        if not path.is_absolute():path=ROOT/path
        data=path.read_bytes()
        if hashlib.sha256(data).hexdigest()!=entry['sha256']:raise ValueError('changed plugin package')
        files['plugins-built/'+path.name]=data
        files['plugins-built/'+path.with_suffix('.json').name]=(json.dumps(entry,indent=2)+'\n').encode('utf-8')
    files['verification/core-plugins.json']=report_path.read_bytes()
    logs={
        'verification/core-plugin-regression.log':ROOT/'build/ep5-core-plugins-20261208/core-plugin-regression.log',
        'verification/reload-regression.log':ROOT/'build/ep5-core-plugins-20261208/reload-regression.log',
        'verification/module-manager-host.log':ROOT/'build/ep5-core-plugins-20261208/module-manager-host.log',
        'verification/capture-regression.log':ROOT/'build/ep5-rec-token-20261208/capture-regression.log'}
    for name,path in logs.items():
        data=path.read_bytes()
        if not data.decode('utf-8',errors='replace').rstrip().endswith('OK'):
            raise ValueError(f'no passing test record: {path.name}')
        files[name]=data
    for name in ('docs/CORE_PLUGIN_ARCHITECTURE.md','docs/LUMINOL_PARITY.md',
                 'firmware/film.h','firmware/film.c','firmware/lut.h','firmware/lut.c',
                 'tests/test_plugin_core.py','tests/test_plugin_package.py','tests/test_module_manager.py',
                 'tests/fixtures/module_manager_host.c','tools/package_core_sdk.py'):
        files[name]=(ROOT/name).read_bytes()
    files['verification/capture-surface.json']=(ROOT/'build/ep5-rec-token-20261208/capture-surface.json').read_bytes()
    files['README-先读.txt']=(
        'E-P5 Core + Plugins 离线 SDK，2026-12-08\n\n'
        '已实现公共照片服务、重定位加载和装卸管理，附独立 LUT/去色插件及来源校验。\n'
        '64 个真实 MN103 拍摄/装卸案例、25 个坏包案例通过；另有 GNU ld 差分与 7 项装卸故障回归。\n'
        '这是当前仓库的开发快照，不是升级固件或可直接放入相机的卡包，不含刷写 BIN。\n'
        '真实引导、SD 可执行驻留、缓存同步、原厂 REC/ISP/JPEG 接入尚未闭合。\n\n'
        '在 ep5-fw-reverse 仓库内按原目录使用；仍需仓库现有固定 MN103 工具链与 CPU 模型。\n'
        '架构、API、重建和后续工作见 docs/CORE_PLUGIN_ARCHITECTURE.md。\n'
        '插件 ABI 是 E5P1/v1，当前只开放照片服务。未来菜单、文件和取景由基座提供真实服务后扩展。\n'
    ).encode('utf-8')
    files['SHA256SUMS']=(''.join(f'{hashlib.sha256(data).hexdigest()}  {name}\n'
                               for name,data in sorted(files.items()))).encode()
    out.parent.mkdir(parents=True,exist_ok=True)
    with out.open('xb') as stream:
        with ZipFile(stream,'w',ZIP_DEFLATED) as archive:
            for name,data in sorted(files.items()):
                info=ZipInfo(name,(2026,12,8,0,0,0));info.compress_type=ZIP_DEFLATED
                archive.writestr(info,data)
    with ZipFile(out) as archive:
        if archive.testzip() is not None:raise ValueError('SDK archive verification failed')
        for name,data in files.items():
            if archive.read(name)!=data:raise ValueError(f'archive mismatch: {name}')
    digest=hashlib.sha256(out.read_bytes()).hexdigest()
    out.with_suffix(out.suffix+'.sha256').write_text(f'{digest}  {out.name}\n',encoding='ascii')
    return dict(path=str(out),bytes=out.stat().st_size,sha256=digest,members=len(files),installable=False)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report',type=Path,required=True);parser.add_argument('--out',type=Path,required=True)
    args=parser.parse_args();print(json.dumps(package(args.report,args.out),ensure_ascii=False,indent=2))
