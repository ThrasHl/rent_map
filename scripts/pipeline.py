"""离线重建、验收、发布与回滚上海租金地图数据。默认只建本地快照。"""
import argparse
from html import escape
import json
from pathlib import Path
import sqlite3
import sys
import zlib

if __package__ in (None,''):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts import build
from src.pipeline import changes, ingest, store


def parser():
    cli = argparse.ArgumentParser(description=__doc__)
    commands = cli.add_subparsers(dest='cmd', required=True)
    generate = commands.add_parser('build', help='构建并验收版本')
    corpus = generate.add_mutually_exclusive_group()
    corpus.add_argument('--inbox-only', action='store_false', dest='archives', help='不读取本地历史归档，只构建增量批次')
    corpus.add_argument('--with-archives', action='store_true', dest='archives', help='包含历史归档，首次构建默认使用')
    generate.set_defaults(archives=None)
    generate.add_argument('--inbox', type=Path, help='增量 JSON 目录，相对项目根目录')
    generate.add_argument('--replace-inbox', action='store_true', help='将增量批次集合替换为收件箱现有文件')
    generate.add_argument('--forget', action='append', default=[], help='从本版本移除一个归档批次，填写其完整摘要')
    generate.add_argument('--start', help='YYYY-MM-DD')
    generate.add_argument('--end', help='YYYY-MM-DD')
    generate.add_argument('--include', action='append', default=[], help='纳入行政区全称或临港')
    generate.add_argument('--exclude', action='append', default=[], help='排除行政区全称或临港')
    generate.add_argument('--reset-scope', action='store_true', help='重新读取 data/scope.json，默认沿用当前版本范围')
    commands.add_parser('history', help='列出本地版本和发布状态')
    report = commands.add_parser('report', help='导出质量报告，默认当前版本')
    report.add_argument('version', nargs='?', type=int)
    diff = commands.add_parser('diff', help='比较指定版本的增删改')
    diff.add_argument('before', type=int)
    diff.add_argument('after', type=int)
    publish = commands.add_parser('publish', help='发布一个已验收版本，默认当前版本')
    publish.add_argument('version', nargs='?', type=int)
    rollback = commands.add_parser('rollback', help='切换当前版本，保留其他快照')
    rollback.add_argument('version', type=int)
    for group in (generate, rollback):
        group.add_argument('--publish', action='store_true', help='同时原子更新 web/data/rent.js')
    return cli


def markdown(report):
    def safe(item):
        return escape(str(item)).replace('|','&#124;').replace('\n',' ').replace('\r',' ')
    lines = [f"# 版本 {report['version']} 的质量报告", '',
             f"{report['scope']['start']} 至 {report['scope']['end']}，含首尾两日。",
             f"{report['records']:,} 条记录，综合计 {report['samples']:,} 份，{report['positions']:,} 个位置。",
             f"跨来源严格同报价 {report['mergeGroups']} 组，另有 {len(report['similar'])} 对近似报价需核对。",
             '标记只提示复核。同一笔可同时包含多种标记。逐条依据和原始链接见同目录 quality.json。', '',
             '| 标记 | 记录数 |','| --- | ---: |']
    for label, n in sorted(report['flagCounts'].items()):
        lines.append(f'| {safe(label)} | {n} |')
    for field, heading in (('sources','分来源样本量，保留各来源记录'), ('districts','各区样本量，已合并严格同报价')):
        grid = report[field]
        months = list(next(iter(grid.values())))
        lines.extend(['', '## '+heading, '', '| 范围 | '+' | '.join(months)+' | 合计 |',
                      '| --- |'+' ---: |'*(len(months)+1)])
        for label, values in grid.items():
            lines.append('| '+safe(label)+' | '+' | '.join(str(n) for n in values.values())+
                         ' | '+str(sum(values.values()))+' |')
    return ('\n'.join(lines)+'\n').encode()


def export_report(db, home, version):
    info = store.info(db, version)
    report = json.loads(zlib.decompress(info['quality']))
    report.update(version=info['id'], checksum=info['checksum'], created=info['created'],
                  parent=info['parent'], changes=json.loads(info['changes']),
                  batches=[r[0] for r in db.execute(
                      'SELECT digest FROM batches WHERE version=? ORDER BY digest', (info['id'],))])
    location = home/'reports'/str(info['id'])
    store.write_atomic(location/'quality.json', build.encode(report).encode())
    store.write_atomic(location/'quality.md', markdown(report))
    return {'version': info['id'], 'records': report['records'], 'samples': report['samples'],
            'usingArchives': report.get('usingArchives',True), 'similarPairs': len(report['similar']), 'batches': report['batches'],
            'report': str(location/'quality.md')}


def history(db, target):
    deployed = store.digest(store.canonical_page(target.read_bytes())) if target.is_file() else None
    versions = []
    for r in db.execute('SELECT id,parent,created,checksum,size,scope,changes FROM versions ORDER BY id DESC'):
        scope = json.loads(r['scope'])
        versions.append({'version':r['id'], 'parent':r['parent'], 'created':r['created'], 'records':r['size'],
                         'start':scope['start'], 'end':scope['end'], 'matchesMap':r['checksum']==deployed,
                         'changes':json.loads(r['changes'])})
    return {'head':store.head(db), 'versions':versions}


def execute(args, home, target):
    with store.catalog(home) as db:
        if args.cmd == 'history':
            return history(db, target)
        if args.cmd == 'diff':
            before = store.restore(db,args.before)
            after = store.restore(db,args.after)
            counts, items = changes.compare(before['rows'], after['rows'], details=True)
            output = home/'reports'/f'diff-{args.before}-{args.after}.json'
            store.write_atomic(output, build.encode({'before':before['scope'], 'after':after['scope'],
                                                     'changes':counts, 'details':items}).encode())
            return {'changes':counts, 'report':str(output)}
        if args.cmd == 'report':
            store.restore(db,args.version)
            return export_report(db,home,args.version)
        if args.cmd == 'build':
            version, added, delta = ingest.rebuild(db, home, args)
            result = {'newVersion':added, 'changes':delta}
        else:
            version = store.info(db,args.version)['id']
            store.checkout(db,version)
            result = {}
        store.restore(db,version)
        result.update(export_report(db,home,version))
        if args.cmd == 'publish' or args.publish:
            # The reversible catalogue is durable before changing the public file.
            db.commit()
            db.execute('BEGIN IMMEDIATE')
            if store.head(db) != version:
                raise ValueError('当前版本已变更，请重新核对后发布')
            result['mapChanged'] = store.publish(db,version,home,target)
        return result


def main():
    args = parser().parse_args()
    home = build.ROOT/'work'/'pipeline'
    target = build.ROOT/'web'/'data'/'rent.js'
    try:
        if any(not p.resolve().is_relative_to(build.ROOT) for p in (target,home)):
            raise ValueError('目标必须位于项目内')
        result = execute(args, home, target)
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except (ValueError, KeyError, TypeError, OSError, sqlite3.Error, zlib.error) as exc:
        print(f'操作未完成，检查输入或存储状态。{exc}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
