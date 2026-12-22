"""Read-only input folders, append-only archived batches and deterministic replay."""
from datetime import date
import json
import zlib
from pathlib import Path
from tempfile import TemporaryDirectory

from scripts import build
from . import changes, quality, store


def unique_object(fields):
    record = {}
    for k, v in fields:
        if k in record:
            raise ValueError(f'重复 JSON 字段 {k}')
        record[k] = v
    return record


def batch(file):
    try:
        incoming = json.loads(file.read_text(encoding='utf-8-sig'), object_pairs_hook=unique_object)
        if not isinstance(incoming, list) or not incoming:
            raise ValueError('需要非空 JSON 数组')
        values = set()
        for i, raw in enumerate(incoming, 1):
            if not isinstance(raw, dict):
                raise ValueError(f'第 {i} 条应为对象')
            if 'date' in raw and 'observedWithin' in raw:
                raise ValueError(f'第 {i} 条日期和观测区间只能填一项')
            for k in ('count','price','rent','area','totalArea','roomArea','lng','lat'):
                if k in raw and type(raw[k]) not in (int,float):
                    raise ValueError(f'第 {i} 条 {k} 应为数值')
            values.add(json.dumps(raw, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(',',':')))
    except (TypeError, ValueError) as err:
        raise ValueError(f'{file.name} 导入失败，{err}') from err
    return ('['+','.join(sorted(values))+']').encode()


def import_files(db, inbox=None, replace=False, forget=()):
    if replace and not inbox:
        raise ValueError('覆盖增量批次时须指定 --inbox')
    imports = {} if replace else store.read_batches(db)
    for key in forget:
        if key not in imports:
            raise ValueError(f'未知批次 {key}')
        del imports[key]
    if inbox:
        location = (build.ROOT / inbox).resolve()
        if not location.is_dir() or not location.is_relative_to(build.ROOT):
            raise ValueError('收件箱应为项目内已有目录')
        files = sorted(location.glob('*.json'))
        if not files:
            raise ValueError('收件箱没有 JSON 文件')
        for file in files:
            if not file.resolve().is_relative_to(location):
                raise ValueError('文件不属于收件箱')
            payload = batch(file)
            imports[store.digest(payload)] = payload
    return imports


def scope_for(db, args):
    if store.head(db) is not None and not args.reset_scope:
        scope = json.loads(store.info(db)['scope'])
    else:
        scope = build.read('scope.json')
    for k in ('start','end'):
        value = getattr(args, k)
        if value is not None:
            if date.fromisoformat(value).isoformat() != value:
                raise ValueError('日期必须写成 YYYY-MM-DD')
            scope[k] = value
    if set(args.include) & set(args.exclude):
        raise ValueError('同一地区不能同时纳入和排除')
    valid = {d['name'] for d in build.DISTRICTS}
    for exclude, areas in [(False,args.include), (True,args.exclude)]:
        for district in areas:
            if district == '临港':
                scope['excludeLingang'] = exclude
            elif district not in valid:
                raise ValueError(f'未知行政区 {district}')
            elif exclude and district not in scope['exclude']:
                scope['exclude'].append(district)
            elif not exclude and district in scope['exclude']:
                scope['exclude'].remove(district)
    return scope


def rebuild(db, home, args):
    scope = scope_for(db, args)
    archives = args.archives
    if archives is None:
        archives = True
        if store.head(db):
            previous_report = json.loads(zlib.decompress(store.info(db)['quality']))
            archives = previous_report.get('usingArchives', True)
    imports = import_files(db, args.inbox, args.replace_inbox, args.forget)
    if not archives and not imports:
        raise ValueError('仅使用收件箱时须提供有效增量批次')
    if archives and not (build.DATA / 'gov.json').is_file():
        raise ValueError('未安装历史归档，请用 --inbox-only --inbox 指定自有批次')
    with TemporaryDirectory(dir=home, prefix='stage-') as folder:
        extras = []
        for key, payload in sorted(imports.items()):
            file = Path(folder) / (key+'.json')
            file.write_bytes(payload)
            extras.append(file)
        data, log = build.build(scope, extras, archives=archives)
    if not data['rows']:
        raise ValueError('没有有效记录，原版本保留')
    previous = store.restore(db)['rows'] if store.head(db) else []
    counts = changes.compare(previous, data['rows'])
    audit = quality.report(data, log, [d['name'] for d in build.DISTRICTS])
    audit['usingArchives'] = archives
    version, created = store.save(db, data, audit, imports, counts)
    return version, created, counts
