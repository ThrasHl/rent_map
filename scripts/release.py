"""Build a repeatable offline ZIP. A public package always uses simulated rents."""
import argparse
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import sys
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts import demo
from src.pipeline import store

ROOT = demo.ROOT


def private_files(root, version=None):
    index = (root/'index.html').read_text(encoding='utf-8-sig')
    _, names = demo.demo_html(index)
    files = {'index.html': index}
    for name in names:
        path = root/name
        if path.resolve() != path:
            raise ValueError(f'资源链接不允许打包 {name}')
        files[name] = path.read_text(encoding='utf-8-sig')
    if version is not None:
        with store.catalog(root/'work'/'pipeline') as db:
            data = store.restore(db,version)
        files[demo.RENT_JS] = store.snapshot_bytes(data).decode('utf8')
    else:
        path = root/demo.RENT_JS
        if not path.is_file() or path.resolve()!=path:
            raise ValueError('本地地图数据不存在或为链接')
        raw = path.read_text(encoding='utf-8-sig')
        if not raw.startswith('window.RENT=') or not raw.rstrip().endswith(';'):
            raise ValueError('本地地图缺少租金数据')
        data = json.loads(raw.rstrip()[len('window.RENT='):-1])
        files[demo.RENT_JS] = raw
    if data.get('demo') or not data['rows']:
        raise ValueError('本地包需要非空的正式快照')
    return files


def archive(files):
    # Fix timestamp, order, permissions and newline for reproducible builds.
    output = BytesIO()
    with ZipFile(output, mode='w') as z:
        for name in sorted(files):
            entry = ZipInfo(name, date_time=(1980,1,1,0,0,0))
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            z.writestr(entry, files[name].encode('utf8'), compress_type=ZIP_DEFLATED, compresslevel=9)
    with ZipFile(output) as z:
        if z.testzip() is not None or set(z.namelist())!=set(files):
            raise ValueError('压缩包校验失败')
    return output.getvalue()


def release(local=False, version=None, root=ROOT):
    if version is not None and not local:
        raise ValueError('历史版本只允许打进本地包')
    folder = root/'work'/'releases'
    if folder.resolve()!=folder:
        raise ValueError('请在独立项目目录内打包')
    files = private_files(root, version) if local else demo.public_files(root)
    label = 'private' if local else 'demo'
    if version is not None:
        label += f'-v{version}'
    dest = folder/f'rent-map-{label}.zip'
    payload = archive(files)
    store.write_atomic(dest, payload)
    checksum = sha256(payload).hexdigest()
    store.write_atomic(dest.with_suffix('.zip.sha256'),f'{checksum}  {dest.name}\n'.encode())
    return dest


if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--local',action='store_true',help='打包个人研究版，禁止上传真实样本')
    cli.add_argument('--version',type=int,help='指定 SQLite 版本，不替换当前页面')
    args=cli.parse_args()
    if args.version is not None and not args.local:
        cli.error('指定版本必须使用 --local')
    print(release(args.local,args.version))
