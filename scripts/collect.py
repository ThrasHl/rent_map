"""Multi-source public rental collection, offline rehearsal and local daily schedule."""
from __future__ import annotations

import argparse
from datetime import date, datetime, timedelta
from pathlib import Path
from hashlib import sha256
import json
import subprocess
import sys
import time

if not __package__:
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

from scripts import build
from src.collectors.runner import HERE, STORE, SHANGHAI, Collector, exclusive, now, read, write
from src.collectors.sources import ROOTS, SourceError
from src.collectors.catalog import ONLINE, LOCAL


def read_clock(value):
    stamp=datetime.strptime(value,'%H:%M').time()
    if stamp.strftime('%H:%M')!=value:
        raise argparse.ArgumentTypeError('请使用 HH:MM')
    return stamp


def next_run(current,at):
    daily=datetime.combine(current.date(),at,SHANGHAI)
    return daily if daily>current else daily+timedelta(days=1)


def options(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest='command',required=True)
    sub.add_parser('demo',help='模拟数据离线演练，重建临时数据，不发布')
    sub.add_parser('status',help='查看正式采集的最近报告')
    sub.add_parser('sources',help='列出在线适配器和离线解析器')
    sub.add_parser('scan',help='只处理本地投递目录新增的来源摘录，不发起网络请求')
    for kind in ('run','schedule','local'):
        p=sub.add_parser(kind,help={'run':'单次采集','schedule':'按上海时间前台调度','local':'验证并导入本地原始摘录'}[kind])
        if kind=='local':
            p.add_argument('--source',choices=tuple(LOCAL),required=True,nargs=1)
            p.add_argument('--file',type=Path,required=True,action='append',help='项目内原始摘录，可重复')
            p.set_defaults(pages=None)
        else:
            p.add_argument('--source',choices=tuple(ROOTS)+tuple(ONLINE),action='append',help='可重复，默认按配置运行')
            p.add_argument('--pages',type=int,help='每个来源的列表页上限，默认按配置运行')
        p.add_argument('--build',action='store_true',help='所有来源成功后运行 SQLite 版本构建')
        p.add_argument('--inbox-only',action='store_true',help='仅按增量批次构建，适用于没有本地历史归档的环境')
        p.add_argument('--publish',action='store_true',help='需配合 --build，显式发布本地地图')
        if kind in ('run','local'):
            p.add_argument('--start',type=date.fromisoformat,help='版本起始日，默认过去一年')
            p.add_argument('--end',type=date.fromisoformat,help='版本结束日，默认上海昨日')
        else:
            p.add_argument('--at',type=read_clock,default='08:30',help='每日触发时刻 HH:MM，默认 08:30')
            p.add_argument('--preview',action='store_true',help='仅显示下次触发时间')
    args=parser.parse_args(argv)
    if getattr(args,'publish',False) and not args.build:
        parser.error('发布必须同时选择 --build --publish')
    if getattr(args,'inbox_only',False) and not args.build:
        parser.error('--inbox-only 须与 --build 同时使用')
    if getattr(args,'source',None) and len(args.source)!=len(set(args.source)):
        parser.error('重复指定来源')
    if getattr(args,'pages',None) is not None and not 1<=args.pages<=1000:
        parser.error('--pages 应为 1–1000 之间的整数')
    return args


def window(day,args):
    end=getattr(args,'end',None) or day-timedelta(days=1)
    try:
        start=end.replace(year=end.year-1)+timedelta(days=1)
    except ValueError:
        start=date(end.year-1,3,1)
    start=getattr(args,'start',None) or start
    if not start<=end<=day:
        raise ValueError('时间范围无效或晚于上海当地今天')
    return start,end


def pipeline_command(args,start,end,folder):
    command=[sys.executable,'-B','-X','utf8',str(HERE/'scripts/pipeline.py'),
             'build','--start',start.isoformat(),'--end',end.isoformat(),'--inbox',str(folder/'inbox')]
    if args.inbox_only:
        command.append('--inbox-only')
    if args.publish:
        command.append('--publish')
    return command


def scan(store,config,day,start):
    """Process new local extracts without submitting private files to any site."""
    root=store/'drop'
    ledger=store/'processed.json'
    records=read(ledger) if ledger.exists() else {}
    if root.resolve()!=root or ledger.resolve()!=ledger:
        raise SourceError('投递目录及处理记录必须位于当前项目内')
    info={}
    if not root.is_dir():
        return info
    for directory in sorted(root.iterdir()):
        if not directory.is_dir():
            continue
        source=directory.name
        if directory.resolve()!=directory or source not in LOCAL:
            raise SourceError('投递目录须使用已登记的本地来源名称')
        inputs=[]
        signatures=[]
        for file in sorted(directory.iterdir()):
            if file.name.startswith('.') or file.suffix=='.tmp':
                continue
            if not file.is_file() or file.resolve()!=file:
                raise SourceError('请只投递普通文件')
            sig=sha256(file.read_bytes()).hexdigest()
            key=source+'/'+file.name
            if records.get(key)==sig:
                continue
            inputs.append(file)
            signatures.append((key,sig))
        if inputs:
            cfg=dict(config,sources=[source])
            result=Collector(store,cfg,day,start).run(inputs)
            info[source]=result['sources'][source]
            if result['ok']:
                records.update(signatures)
                write(ledger,records)
    return info


def once(args,store=STORE):
    config=read(HERE/'config/collect.json')
    if args.command=='scan':
        day=now().date()
        with exclusive(store):
            sources=scan(store,config,day,window(day,args)[0])
            print(json.dumps(sources,ensure_ascii=False,indent=2))
            return int(any(r['status']=='failed' for r in sources.values()))
    demo=None
    if args.command=='demo':
        from src.collectors.rehearsal import generate
        demo=generate()
        day=date.fromisoformat(demo['day'])
        start,end=window(day,args)[0],day
        store=store/'demo'
        config.update(sources=list(ROOTS),govPages=len(demo['gov']))
    else:
        day=now().date()
        start,end=window(day,args)
        config['useArchives']=not args.inbox_only
        if args.source:
            config['sources']=args.source
        if args.command=='local':
            args.file=[(HERE/path).resolve() for path in args.file]
            if any(not path.is_relative_to(HERE) or not path.is_file() for path in args.file):
                raise SourceError('仅接受项目目录中的文件')
        if args.pages is not None:
            config['govPages']=args.pages
            config['perSourcePages']={}
    job=Collector(store,config,day,start,demo=demo)
    with exclusive(store):
        scanned=scan(store,config,day,start) if args.command=='schedule' else {}
        report=job.run(getattr(args,'file',()))
        if scanned:
            report['local_sources']=scanned
            if any(r['status']=='failed' for r in scanned.values()):
                report['ok']=False
        report['window']=[start.isoformat(),end.isoformat()]
        if report['ok']:
            if demo is not None:
                # Exercise unit checks without importing private archives or creating real versions.
                scope=dict(build.read('scope.json'),start=start.isoformat(),end=end.isoformat())
                inputs=sorted(job.inbox.glob('*.json'))
                samples=[r for path in inputs for r in read(path)]
                for row in samples:
                    build.area_basis.prepare(row,'',{},scope['hallWeight'])
                    build.validate(row)
                merged=dict(scope=scope,river=build.RIVER,rows=samples,demo=True)
                write(store/'preview.json',merged)
                report['preview_rows']=len(merged['rows'])
            elif args.build:
                cmd=pipeline_command(args,start,end,store)
                if not any(job.inbox.glob('*.json')) and not args.inbox_only:
                    pos=cmd.index('--inbox')
                    del cmd[pos:pos+2]
                try:
                    result=subprocess.run(cmd,cwd=HERE,check=False)
                    report['build_exit']=result.returncode
                    report['ok']=result.returncode==0
                except OSError:
                    report['build_exit']=None
                    report['ok']=False
                if not report['ok']:
                    job.failure('pipeline',f"版本构建或发布失败，退出码 {report['build_exit']}")
                report['published']=args.publish and report['ok']
        job.log(report)
    print(json.dumps(report,ensure_ascii=False,indent=2),flush=True)
    return 0 if report['ok'] else 1


def main(argv=None):
    args=options(argv)
    try:
        if args.command=='sources':
            cfg=read(HERE/'config/collect.json')
            print(json.dumps(dict(active=cfg['sources'],
                                  online=dict(ROOTS,**{k:v.BASE for k,v in ONLINE.items()}),
                                  local=list(LOCAL)),ensure_ascii=False,indent=2))
            return 0
        if args.command=='status':
            print(json.dumps(read(STORE/'latest.json'),ensure_ascii=False,indent=2))
            return 0
        if args.command=='schedule':
            while True:
                when=next_run(now(),args.at)
                print('下次采集',when.isoformat(),flush=True)
                if args.preview:
                    return 0
                while (delay:=(when-now()).total_seconds())>0:
                    time.sleep(min(60,delay))
                if once(args):
                    print('本次有失败来源，未发布。检查失败日志后手动恢复任务。',file=sys.stderr)
                    return 1
        return once(args)
    except (OSError,SourceError,ValueError,KeyError) as exc:
        print('采集终止',exc,file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print('已停止，同日确认来源正常后可继续采集。',file=sys.stderr)
        return 130


if __name__=='__main__':
    raise SystemExit(main())
