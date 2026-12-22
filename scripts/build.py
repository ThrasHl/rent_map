"""Build a file:// compatible, reproducible local dataset. Only Python stdlib is needed."""
import argparse
from bisect import bisect_left
import calendar
from collections import Counter, defaultdict
from datetime import date
from functools import lru_cache
import json
import math
from pathlib import Path
from urllib.parse import urlsplit

if __package__:
    from . import area_basis
else:
    import area_basis

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'data'


def read(path):
    return json.loads((DATA / path).read_text(encoding='utf-8-sig'))


def review_area(source, name, area):
    """Exact project exceptions stay local, never in the source code."""
    path = ROOT / 'work' / 'collect' / 'area_exclusions.json'
    return path.is_file() and [source, name, area] in read(path)


def encode(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(',', ':'))


DISTRICTS = read('basemap_districts.json')
STATIONS = {s['name']:s for s in read('metro.json')['stations']}
RIVER = read('basemap_dazhi.json')
BANK_X = [p[0] for p in RIVER]
PLACES = defaultdict(list)
for place in read('basemap_places.json'):
    if place['kind'] in {'landuse=residential','building=apartments','building=residential'} and place['name']:
        PLACES[place['name']].append(place)


def bounds(ring):
    x,y = zip(*ring)
    return min(x), min(y), max(x), max(y)


POLYGONS = [(d['name'],bounds(p[0]),p) for d in DISTRICTS for p in d['polygons']]


def inside(x, y, ring):
    odd = False
    a,b = ring[-1]
    for c,d in ring:
        if (b>y) != (d>y) and x < (c-a)*(y-b)/(d-b)+a:
            odd = not odd
        a,b = c,d
    return odd


@lru_cache(maxsize=None)
def district(x, y):
    for name,(left,bottom,right,top),rings in POLYGONS:
        if left<=x<=right and bottom<=y<=top and inside(x,y,rings[0]) and not any(inside(x,y,h) for h in rings[1:]):
            return name
    return None


def south_of_river(x,y):
    if x < BANK_X[0]:
        return False
    i = min(len(RIVER)-1,max(1,bisect_left(BANK_X,x)))
    (a,b),(c,d) = RIVER[i-1:i+1]
    return y <= b+(d-b)*(min(x,c)-a)/(c-a)


def km(a,b):
    return math.hypot(95.2*(a['lng']-b['lng']), 111.2*(a['lat']-b['lat']))


def indexed(prefix):
    for f in sorted(DATA.glob(prefix+'_*.json')):
        part = read(f)
        for name,area,day,rent,idx,*other in part['rows']:
            row = dict(name=name, area=area, date=day, rent=rent, url=part['urls'][idx])
            if other:
                row['station'],row['meters'] = other
            yield row


def anjuke(log):
    # Indexed whole-unit listings. The index provides a relative snapshot age, not posting day.
    data = read('anjuke.json')
    if data['checked'] != '2026-12-18':
        raise ValueError('重新核实快照时间段')
    seen = set()
    for name,a,age,rent,idx,region in data['rows']:
        if age not in ('last week','yesterday','2 days ago','3 days ago','4 days ago','5 days ago'):
            raise ValueError(age)
        key = (name,a,rent,region)
        if key in seen:
            continue
        seen.add(key)
        area='浦东新区' if region=='浦东' else region+'区'
        matches=[p for p in PLACES[name] if district(p['lng'],p['lat'])==area]
        if len(matches)!=1:
            log['安居客缺少同区唯一定位']+=1
            continue
        p=matches[0]
        yield dict(name=name,area=a,rent=rent,price=round(rent/a,4),district=area,
                   count=1,month='2026-12',observedWithin=['2026-12-01','2026-12-17'],
                   source='安居客',kind='市场挂牌',url=data['urls'][idx],
                   leaseMode='整租',areaBasis='整套面积',evidence='公开整租快照的同一条房源。',
                   lng=p['lng'],lat=p['lat'],locationUrl='https://www.openstreetmap.org/'+p['osm'],
                   note=f'整租搜索快照，2026-12-18 检索时索引标注 {age}，仅确定本月截点前可见，未推算发布日期。')


def station_records():
    previous = read('observations.json')
    yield from previous
    archived = {(r['contractUrl'],r['date'],r['area'],r['rent']) for r in previous}
    for f in sorted((ROOT/'work'/'contracts').glob('*.json')):
        page = read(f)
        if page['station']:
            for r in page['rows']:
                if ('https://sh.5i5j.com'+r['href'],r['date'],r['area'],r['rent']) in archived:
                    continue
                yield dict(r, url='https://sh.5i5j.com'+page['path'],
                           contractUrl='https://sh.5i5j.com'+r['href'], station=page['station'])


def leases(log):
    district_links = read('lease_districts.json')
    layouts = {(l['name'],l['area'],l['date'],l['rent']):l for l in read('layouts_large.json')}
    seen = set()
    for offer, rows in [(False, station_records()), (False, indexed('contract_index')),
                        (False, indexed('district_index')), (False, indexed('early_index')),
                        (False, layouts.values()), (True, indexed('listing_index'))]:
        for r in rows:
            n,a,t,m = r['name'],r['area'],r['date'],r['rent']
            key = (offer,n,a,t,m)
            if key in seen:
                log['重复房源'] += 1
                continue
            if a<=0 or m<=0:
                log['金额或面积无效'] += 1
                continue
            station = STATIONS.get(r.get('station'))
            places = PLACES[n]
            # Only exact district anchors recorded from the public filter menu are eligible.
            linked = next((d for link,d in district_links.items() if r['url'].startswith(link)),None)
            if linked:
                places = [p for p in places if district(p['lng'],p['lat'])==linked]
            if station:
                places = [p for p in places if km(p,station) <= 2.5]
            point = {}
            if len(places) == 1:
                p = places[0]
                point = dict(lng=p['lng'], lat=p['lat'], locationUrl='https://www.openstreetmap.org/'+p['osm'])
            elif station and ('meters' not in r or r['meters']<=1500):
                point = dict(station=r['station'])
            else:
                log['无唯一小区或站点定位'] += 1
                continue
            seen.add(key)
            note = '平台整租挂牌，按发布日归月，报价可能更新。' if offer else '平台租房成交页，按签约日归月。'
            if 'meters' in r:
                note += f"页面标注距{r['station']}站 {r['meters']} 米。"
            if 'station' in point:
                note += '使用平台关联站点，非房屋坐标。'
            else:
                note += '按同名住宅地物定位。'
            if 'contractUrl' in r:
                point['contractUrl']=r['contractUrl']
            if offer:
                point.update(leaseMode='整租',areaBasis='整套面积',evidence='整租挂牌同一条目的租金和面积。')
            else:
                layout=layouts.get((n,a,t,m))
                if layout:
                    point.update(bedrooms=layout['bedrooms'],halls=layout['halls'],
                                 bathrooms=layout['bathrooms'],evidenceUrl=layout['url'])
            yield dict(name=n,area=a,rent=m,date=t,month=t[:7],source='我爱我家',url=r['url'],
                       kind='市场挂牌' if offer else '市场成交', price=round(m/a,4), count=1,note=note,**point)


def validate(r):
    for key in ('name','source','kind','month','url','note'):
        if not isinstance(r[key],str) or not r[key].strip():
            raise ValueError(f'未填字段 {key}')
    if 'date' in r and (date.fromisoformat(r['date']).isoformat()!=r['date'] or r['date'][:7]!=r['month']):
        raise ValueError('日期与月份不一致')
    date.fromisoformat(r['month']+'-01')
    for key in ('url','locationUrl','contractUrl','termsUrl','listUrl','evidenceUrl'):
        if key in r:
            u = urlsplit(r[key])
            if u.scheme not in ('https','http') or not u.hostname:
                raise ValueError(f'链接格式错误 {key}')
    if 'district' in r and r['district'] not in {d['name'] for d in DISTRICTS}:
        raise ValueError('行政区名称无效')
    if isinstance(r['price'],bool) or isinstance(r['count'],bool):
        raise ValueError('价格、样本数应为数值')
    if not math.isfinite(r['price']) or r['price']<=0 or not isinstance(r['count'],int) or r['count']<1:
        raise ValueError('单价或样本数错误')
    if 'rent' in r or 'area' in r:
        if not (r['rent']>0 and r['area']>0 and math.isclose(r['price'],r['rent']/r['area'],abs_tol=.01)):
            raise ValueError('金额与单价不符')
    if 'station' in r:
        if r['station'] not in STATIONS or 'lng' in r or 'lat' in r:
            raise ValueError('站名不存在或同时提供了站点和坐标')
    elif not (math.isfinite(r['lng']) and math.isfinite(r['lat'])):
        raise ValueError('坐标错误')


def tag_shared_quotes(rows, log):
    """Retain every source link but count exact, cross-posted offers once in pooled means."""
    quotes = defaultdict(list)
    for row in rows:
        row.pop('jointQuote', None)
        if (row['kind']=='市场挂牌' and row['precision']=='小区' and row['count']==1
                and 'date' in row and 'rent' in row):
            key = tuple(row[k] for k in ('name','district','lng','lat','date','area','rent','price','leaseMode','areaBasis'))
            if row['areaBasis']=='户型估算':
                key+=(row['totalArea'],row['bedrooms'],row['halls'])
            quotes[key].append(row)
    for matching in quotes.values():
        if len(matching)<2 or len({r['source'] for r in matching})!=len(matching):
            continue
        log['跨来源同报价组']+=1
        log['综合统计合并条数']+=len(matching)-1
        for row in matching:
            row['jointQuote']=log['跨来源同报价组']
            row['note']+='同日同小区、坐标、面积及价格跨平台一致，综合统计仅计一次。'


def build(scope, extra=(), *, archives=True):
    """Run the same validation on the saved research corpus or only supplied inputs."""
    start,end = date.fromisoformat(scope['start']),date.fromisoformat(scope['end'])
    if start>end or not set(scope['exclude']) <= {d['name'] for d in DISTRICTS}:
        raise ValueError('时间或排除区名错误')
    low, high = scope['priceRange']
    if not 0 < low < high or scope['minArea'] < 0:
        raise ValueError('核验区间无效')
    log, rows, keys = Counter(), [], set()
    reviews, sets = {}, []
    if archives:
        reviews = {area_basis.identity(r):r for r in read('area_review.json')}
        sets = [('', leases(log)), ('', anjuke(log))]
        sets.extend((f.relative_to(DATA).as_posix(),read(f)) for f in sorted((DATA/'imports').glob('*.json')))
        for filename in ('market.json','gov.json','extra.json','extra_smart.json','extra_other.json'):
            sets.append((filename,read(filename)))
    sets.extend((str(filename),read(filename)) for filename in extra)
    for archive,batch in sets:
        for raw in batch:
            row = dict(raw)
            if row['kind']=='市场租赁' and row['source']=='Jason Shanghai Homes':
                row['kind']='市场挂牌'
                if '街道或弄堂，点位近似' in row['note']:
                    row['precision']='街巷'
            if not area_basis.prepare(row,archive,reviews,scope['hallWeight']):
                log['复核为非住宅']+=1
                continue
            validate(row)
            first = date.fromisoformat(row.get('date', row['month']+'-01'))
            last = first if 'date' in row else first.replace(day=calendar.monthrange(first.year,first.month)[1])
            if 'observedWithin' in row:
                first,last=map(date.fromisoformat,row['observedWithin'])
                if first>last or first.isoformat()[:7]!=row['month'] or last.isoformat()[:7]!=row['month']:
                    raise ValueError('快照时间范围不符')
            if first<start or last>end:
                log['时间范围外或跨过边界']+=1
                continue
            if not low<=row['price']<=high or ('area' in row and row['area']<scope['minArea']):
                log['单价或面积超出核验区间']+=1
                continue
            if 'station' in row:
                s=STATIONS[row['station']]
                row.update(lng=s['lng'],lat=s['lat'],precision='站点')
            row.setdefault('precision','小区')
            x,y=row['lng'],row['lat']
            area=district(x,y)
            if not area or area in scope['exclude'] or row.get('district') in scope['exclude']:
                log['排除区或市界外']+=1
                continue
            if scope['excludeLingang'] and ('临港' in row['name'] or (area=='浦东新区' and south_of_river(x,y))):
                log['临港']+=1
                continue
            if 'district' in row and row['district']!=area:
                row['note']+=f"来源标注{row['district']}，按定位点所在区统计。"
                log['按坐标重归区']+=1
            row['district']=area
            key=tuple(row.get(k) for k in ('source','url','name','date','month','kind','price','area','lng','lat','leaseMode','areaBasis'))
            if key in keys:
                log['重复记录']+=1
                continue
            keys.add(key)
            rows.append(row)
    rows.sort(key=lambda r:(r['month'],r.get('date',''),r['source'],r['name']))
    # The public platform has no posting timestamp. Retain the earliest observed
    # snapshot of each listing (including its room ID) per calendar month.
    portal_seen=set()
    deduped=[]
    for row in rows:
        if row['source']=='上海市住房租赁公共服务平台':
            identity=(row['month'],row['url'])
            if identity in portal_seen:
                log['公共平台同月重复快照']+=1
                continue
            portal_seen.add(identity)
        deduped.append(row)
    rows=deduped
    tag_shared_quotes(rows,log)
    return dict(scope=scope,river=RIVER,rows=rows),log


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--start')
    parser.add_argument('--end')
    parser.add_argument('--include',action='append',default=[],help='纳入指定排除区，或使用 临港')
    parser.add_argument('--add',action='append',default=[],help='额外数据文件，路径相对于 data')
    parser.add_argument('--inbox-only', action='store_true', help='仅使用 --add 指定的自有样本，跳过历史归档')
    args=parser.parse_args()
    scope=read('scope.json')
    for k in ('start','end'):
        if getattr(args,k):
            scope[k]=getattr(args,k)
    for d in args.include:
        if d=='临港':
            scope['excludeLingang']=False
        else:
            scope['exclude'].remove(d)
    data,log=build(scope,args.add,archives=not args.inbox_only)
    rows=data['rows']
    if not rows:
        raise ValueError('范围内没有数据，保留原地图')
    print(len(rows), 'records',len({(r['lng'],r['lat']) for r in rows}),'locations')
    for k in ('source','kind','month','precision','district','areaBasis'):
        print(k,dict(Counter(r[k] for r in rows)))
    print(dict(log))
    out=ROOT/'web'/'data'/'rent.js'
    temp=out.with_suffix('.tmp')
    temp.write_text('window.RENT='+encode(data)+';\n',encoding='utf-8')
    temp.replace(out)
    (ROOT/'work').mkdir(exist_ok=True)
    (ROOT/'work'/'report.json').write_text(encode(dict(log)), encoding='utf-8')


if __name__=='__main__':
    main()
