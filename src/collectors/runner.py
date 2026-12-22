"""Write private per-day checkpoints, then immutable UTF-8 inbox batches."""
from contextlib import contextmanager
from datetime import datetime, timezone, timedelta
import json
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urljoin

from scripts import build, market
from . import sources as src
from .web import PublicClient
from . import intake, catalog

SHANGHAI = timezone(timedelta(hours=8))
HERE = Path(__file__).resolve().parents[2]
STORE = HERE/'work'/'collect'


def now():
    return datetime.now(SHANGHAI)


def read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def write(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    payload=build.encode(obj)+'\n'
    with NamedTemporaryFile(dir=path.parent, mode='w', encoding='utf-8',
                            suffix='.tmp', delete=False) as handle:
        handle.write(payload)
    Path(handle.name).replace(path)


@contextmanager
def exclusive(folder):
    """Process lock is released even if the interpreter is interrupted."""
    import os
    folder.mkdir(parents=True,exist_ok=True)
    with (folder/'run.lock').open('a+b') as handle:
        try:
            if os.name=='nt':
                import msvcrt
                handle.seek(0)
                msvcrt.locking(handle.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError as exc:
            raise src.SourceError('已有采集程序运行，或工作目录无法加锁') from exc
        yield


def check_config(cfg):
    names=cfg['sources']
    if not isinstance(names,list) or not names or len(set(names))!=len(names) or set(names)-src.ROOTS.keys()-catalog.ONLINE.keys()-catalog.LOCAL.keys():
        raise ValueError('来源未注册或出现重复名称')
    for name, pages in cfg.get('perSourcePages',{}).items():
        if name not in catalog.ONLINE or type(pages)!=int or not 1<=pages<=1000:
            raise ValueError('请检查 perSourcePages 中的来源或页数')
    for key,low,high in [('intervalSeconds',2,3600),('timeoutSeconds',1,120),('govPages',1,1000)]:
        if type(cfg[key])!=int or not low<=cfg[key]<=high:
            raise ValueError(f'{key} 须为 {low}–{high} 之间的整数')


class Collector:
    def __init__(self, folder, cfg, day, start, *, demo=None, factory=PublicClient, clock=now):
        check_config(cfg)
        self.root,self.cfg,self.day,self.start=folder,cfg,day,start
        self.demo,self.factory,self.clock=demo,factory,clock
        if demo is not None:
            self.cfg=dict(cfg,sources=[n for n in cfg['sources'] if n in src.ROOTS])
        self.scope=build.read('scope.json')
        self.inbox=folder/'inbox'
        self.cache=folder/'checkpoints'/day.isoformat()

    def check_date(self):
        if self.demo is None and self.clock().date()!=self.day:
            raise src.SourceError('跨上海自然日，停止本次采集，下次重新取样')

    def fetch_gov(self, client, page):
        if self.demo is not None:
            return self.demo['gov'][page-1]
        client.check(src.GOV_INDEX)
        return src.gov_page(client.json(src.GOV_API,src.gov_form(page)),page)

    def fetch_market(self, client):
        if self.demo is not None:
            payload=self.demo['market']
        else:
            parser=market.MapParser()
            parser.feed(client.get(market.MAP))
            if not parser.inventory:
                raise src.SourceError('地图 HTML 结构变化或访问验证')
            url=urljoin(market.MAP,parser.inventory)
            payload=client.json(url)
        return src.sanitize_market(payload,self.day)

    def batch(self, name, info, client):
        count=self.cfg['govPages'] if name=='gov' else 1
        for page in range(1,count+1):
            file=self.cache/name/f'{page}.json'
            if file.exists():
                obj=read(file)
                info['cache_hits']+=1
            else:
                self.check_date()
                obj=self.fetch_gov(client,page) if name=='gov' else self.fetch_market(client)
                self.check_date()
            if name=='gov':
                info['records']+=len(obj['items'])
                rows=list(src.gov_rows(obj,self.day))
            else:
                info['records']+=len(obj['listings'])
                info['inventory_date']=obj['date']
                rows=list(src.market_rows(obj,self.day,self.start,self.scope))
            valid=[r for r in rows if src.eligible(r,self.scope)]
            if self.demo is not None:
                for index,row in enumerate(valid):
                    row.update(name='模拟房源·'+row['name'],source='模拟·'+row['source'],
                               url=f'https://example.invalid/demo/{name}/{page}/{index}',
                               note='离线演练，价格、房源和日期均为模拟，不用于正式统计。',
                               evidence='仅验证字段格式和计算过程。')
            info['eligible']+=len(valid)
            # Never persist an unexpected response or an unvalidated detail object.
            if not file.exists():
                write(file,obj)
            info['pages']+=1
            yield from valid
            if name=='gov' and page>=obj['pages']:
                break

    def external(self, name, info, client, paths):
        # Cache only normalized records, never arbitrary remote HTML, user metadata or cookies.
        raw=[]
        if paths:
            for path in paths:
                rows=list(catalog.LOCAL[name].read_local(path,self.day,self.start,self.scope))
                raw.extend(rows)
                info['records']+=len(rows)
                info['pages']+=1
        else:
            pages=self.cfg.get('perSourcePages',{}).get(name,self.cfg['govPages'])
            key=f"{self.start.isoformat()}-{pages}.json"
            cache=self.cache/name/key
            saved=read(cache) if cache.exists() else None
            if saved and saved['scope']==self.scope:
                raw=saved['rows']
                info.update(cache_hits=saved['pages'],pages=saved['pages'],records=saved['records'])
            else:
                self.check_date()
                for n, rows in catalog.ONLINE[name].collect(client,self.day,self.start,self.scope,pages):
                    self.check_date()
                    raw.extend(rows)
                    info['records']+=n
                    info['pages']+=1
        valid=intake.verified(raw,self.scope,self.day,self.start,info)
        if not valid:
            raise src.SourceError('无有效记录，请检查时段、定位和来源结构')
        new=intake.unique(valid,self.inbox,info,self.cfg.get('useArchives',True))
        self.check_date()
        if not paths and not info['cache_hits']:
            write(cache,dict(scope=self.scope,rows=valid,records=info['records'],pages=info['pages']))
        if new:
            file=self.inbox/f'{name}-{self.day.isoformat()}-{self.run_id}.json'
            write(file,new)
            info['file']=file.name
        info['status']='ok'

    def ingest(self, name, info, client):
        # Monthly public portal snapshots are not retrospectively assigned to another day.
        files=sorted(self.inbox.glob(f'{name}-*.json'))
        if name=='gov':
            files=[p for p in files if p.name.startswith('gov-'+self.day.isoformat()[:7])]
            if any(not p.name.startswith(f'gov-{self.day.isoformat()}-') for p in files):
                info['status']='monthly_snapshot_kept'
                return
        elif self.demo is None and self.cfg.get('useArchives',True) and (build.DATA/'market.json').is_file():
            files.append(build.DATA/'market.json')
        def key(r):
            if name=='gov':
                return r['url']
            return r['url'],r['date'],r['rent'],r['area']
        seen={key(r) for f in files for r in read(f)}
        new=[]
        for row in self.batch(name,info,client):
            identity=key(row)
            if identity in seen:
                info['duplicate']+=1
                continue
            seen.add(identity)
            new.append(row)
        if not info['eligible']:
            raise src.SourceError('无可用房源，检查更新日期、地理覆盖或页面结构')
        if new:
            self.check_date()
            file=self.inbox/f'{name}-{self.day.isoformat()}-{self.run_id}.json'
            write(file,new)
            info.update(new=len(new),file=file.name)
        info['status']='ok'

    def run(self, paths=()):
        self.root.mkdir(parents=True,exist_ok=True)
        self.run_id=now().strftime('%Y%m%dT%H%M%S%f')
        report={'id':self.run_id, 'sample_day':self.day.isoformat(), 'demo':self.demo is not None,
                'start':self.start.isoformat(), 'sources':{}, 'ok':True}
        clients={}
        stopped=set()
        for name in self.cfg['sources']:
            info=dict(status='failed',pages=0,records=0,eligible=0,duplicate=0,new=0,cache_hits=0)
            report['sources'][name]=info
            client=None
            host=None
            previous_requests=previous_retries=0
            try:
                if paths:
                    self.external(name,info,None,paths)
                else:
                    host=src.ROOTS[name] if name in src.ROOTS else catalog.ONLINE[name].BASE
                    if host in stopped:
                        raise src.SourceError('同站点其他入口已停止，本次不再请求')
                    if host not in clients:
                        clients[host]=self.factory(host,self.cfg)
                    client=clients[host]
                    previous_requests,previous_retries=client.requests,client.retries
                    if name in src.ROOTS:
                        self.ingest(name,info,client)
                    else:
                        self.external(name,info,client,())
            except Exception as exc:
                # Failure of one site never triggers a retry or stops another independent source.
                if host:
                    stopped.add(host)
                report['ok']=False
                reason='源站格式变化或采集失败'
                if isinstance(exc,(src.SourceError,ValueError)):
                    reason=str(exc)
                elif isinstance(exc,KeyError):
                    reason=f'缺少字段 {exc}'
                elif isinstance(exc,OSError):
                    reason='网络或文件系统错误'
                info['error']=type(exc).__name__+' '+reason
                self.failure(name,info['error'],next_page=info['pages']+1)
            finally:
                info['requests']=client.requests-previous_requests if client else 0
                info['timeout_retries']=client.retries-previous_retries if client else 0
        report['offline_import']=bool(paths)
        self.log(report)
        return report

    def failure(self,source,error,**details):
        with (self.root/'failures.jsonl').open('a',encoding='utf8') as log:
            log.write(build.encode(dict(id=self.run_id,source=source,day=self.day.isoformat(),
                                        error=error,**details))+'\n')

    def log(self,report):
        write(self.root/'reports'/(self.run_id+'.json'),report)
        write(self.root/'latest.json',report)
