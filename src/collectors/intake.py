"""Common evidence, unit, geography, and duplicate checks for source adapters."""
from collections import Counter
from datetime import date
from math import isfinite
from functools import lru_cache
from urllib.parse import urlsplit

from scripts import build, area_basis
from . import sources as src
from .catalog import LISTING_IDS

ALLOWED = frozenset("""
area areaBasis bathrooms bedrooms contractUrl count date district evidence evidenceUrl
hallWeight halls kind lat leaseMode listUrl lng locationUrl meters month name nearStation
note observedWithin precision price rent roomArea source station termsUrl totalArea url
""".split())


def normalized(raw, scope, day, start):
    """Return a checked, reusable raw observation without adding coords to station records."""
    unknown = raw.keys() - ALLOWED
    if unknown:
        raise src.SourceError('新增字段尚未审核 '+','.join(sorted(unknown)))
    row = dict(raw)
    mode = row['leaseMode']
    if mode not in ('整租','合租','项目'):
        raise src.SourceError('新来源缺少明确租赁方式或项目口径')
    if not row.get('evidence') or not isinstance(row['evidence'],str):
        raise src.SourceError('缺少计价证据')
    if mode == '项目':
        if 'rent' in row or 'area' in row or row['kind'] == '市场挂牌':
            raise src.SourceError('不允许单套挂牌冒充项目均价')
    else:
        if not area_basis.positive(row['rent']) or row['count']!=1:
            raise src.SourceError('单条租赁需为一套或一个房间的正月租')
        if mode == '合租':
            if 'roomArea' not in row and 'totalArea' not in row:
                raise src.SourceError('合租需明确房间面积，或整套面积和室厅数')
            if 'roomArea' in row and 'totalArea' in row and row['roomArea']>=row['totalArea']:
                raise src.SourceError('合租房间面积必须小于整套面积')
            if 'roomArea' not in row:
                if row['areaBasis']!='户型估算' or row['bedrooms']<2:
                    raise src.SourceError('仅在有多室及明确厅数时估算合租')
        elif not area_basis.positive(row['area']):
            raise src.SourceError('整租面积须大于零')
    # Recompute from the explicit bedroom area or layout even when the supplier
    # also supplied a calculated price. Never accept the flat as a room.
    area_basis.prepare(row,'',{},scope['hallWeight'])
    build.validate(row)
    if 'date' in row:
        if 'observedWithin' in row:
            raise src.SourceError('精确日期与快照范围不可并列')
        when=date.fromisoformat(row['date'])
        if when>day:
            raise src.SourceError('样本日期晚于采集日')
        if when<start:
            return None
    elif 'observedWithin' in row:
        a,b=map(date.fromisoformat,row['observedWithin'])
        if a>b or b>day or a.isoformat()[:7]!=row['month'] or b.isoformat()[:7]!=row['month']:
            raise src.SourceError('快照日期范围错误')
        if a<start:
            return None
    elif row['month']<start.isoformat()[:7] or row['month']>day.isoformat()[:7]:
        return None
    if not src.eligible(row,scope):
        return None
    if 'station' in row:
        if 'meters' in row and not (type(row['meters']) in (int,float) and
                                    isfinite(row['meters']) and 0<=row['meters']<=1500):
            return None
        row['precision']='站点'
    return row


def district(row):
    pt=build.STATIONS[row['station']] if 'station' in row else row
    return build.district(pt['lng'],pt['lat'])


def identities(row):
    # No approximate property-name, district aliases or rounded rent matching.
    mode=row['leaseMode']
    source=row['source']
    place=(source,row['kind'],row['name'],district(row))
    if mode=='项目':
        yield ('project',*place,row['month'],row.get('date'),row['price'],row['count'])
        if row['kind']=='公租房':
            yield ('price-table',row['name'],row['month'],row['price'],district(row))
        if source=='上海市房屋管理局':
            yield ('bureau',*place,row['month'])
        return
    if source in ('相寓','我爱我家') and row['kind']=='市场挂牌':
        yield ('common-supply',row['name'],row['month'],mode,row['rent'],row['area'])
    if source=='上海市住房租赁公共服务平台':
        yield ('portal',source,row['month'],row['url'])
    if source in LISTING_IDS and not (source=='安居客' and 'observedWithin' in row):
        link=urlsplit(row['url'])
        yield ('detail',source,link.path if source=='房天下' else row['url'])
    yield ('quote',*place,mode,row.get('date'),row['month'],row['rent'],row['area'])
    if source in ('iStay','相寓','Wellcee 唯心所寓','SmartShanghai','Shanghai Rentals','Reach Home','ChinaHomeRent'):
        yield ('listing-month',source,row['url'],row['month'],row['area'],row['rent'])
    if mode=='合租' or source in ('安居客','58同城','上海中原地产','房天下','上海租房网','ChinaHomeRent','Wellcee 唯心所寓','自如寓'):
        yield ('monthly',*place,mode,row['month'],row['rent'],row['area'])
    if source=='我爱我家':
        yield ('five',source,row['kind'],row['name'],row.get('date'),row['area'],row['rent'])


@lru_cache(maxsize=1)
def reference():
    return build.build(build.read('scope.json'))[0]['rows']


def known(inbox, sources, archives=True):
    sources.add('上海市房屋管理局')
    if '相寓' in sources or '我爱我家' in sources:
        sources.update(('相寓','我爱我家'))
    seen=set()
    def add(rows):
        for row in rows:
            if row['source'] in sources:
                seen.update(identities(row))
    if archives and (build.DATA/'observations.json').exists():
        add(reference())
    for file in sorted(inbox.glob('*.json')):
        add(build.read(file.resolve()))
    return seen


def verified(raw_rows, scope, day, start, info):
    counts=Counter()
    filtered=[]
    for raw in raw_rows:
        row=normalized(raw,scope,day,start)
        if row is None:
            continue
        counts[row['areaBasis']]+=1
        filtered.append(row)
    info['eligible']=len(filtered)
    info['area_basis']=dict(counts)
    info['filtered']=len(raw_rows)-len(filtered)
    return filtered


def unique(rows, inbox, info, archives=True):
    seen=known(inbox,{r['source'] for r in rows}, archives)
    result=[]
    for row in rows:
        keys=set(identities(row))
        if keys & seen:
            info['duplicate']+=1
            continue
        seen.update(keys)
        result.append(row)
    info['new']=len(result)
    info['new_by_source']=dict(Counter(r['source'] for r in result))
    info['new_by_basis']=dict(Counter(r['areaBasis'] for r in result))
    return result
