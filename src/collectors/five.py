"""我爱我家上海公开列表索引的本地增量解析。不主动请求网站。

read_local 读取 UTF-8 .txt 公开网页索引文本，或 .jsonl 人工复核摘录。
文本每个来源块首行以“ (https://sh.5i5j.com/zufang/页面路径/)”结尾，
随后保留原始标题、户型行、小区和站距行、发布行、月租及出租方式。
非住宅用途、同日同户型冲突、一室百平及以上、60 ㎡以上低于 30 元/㎡/月、
一室 60 ㎡以上低于 45 元/㎡/月列为待核，不仅凭大小或总价推断出租方式。
只提取字段完整、逐项相符的列表记录。JSONL 每行一个对象，字段为
name,date,area,rent,bedrooms,halls,leaseMode,url，地铁关联需同时包含
station 和 meters。合租另需 roomArea、facing、floor，且双重标注为合租房间。
人工摘录中的 area 必须已核实为实际出租部分的标注面积。
"""
from collections import Counter, defaultdict
from datetime import date
import json
from math import isfinite
from pathlib import Path
import re
from urllib.parse import urlsplit

from scripts import build
from .sources import SourceError
from .meethome import in_area

BASE = 'https://sh.5i5j.com'
SOURCE = '我爱我家'
CARD = re.compile(
    r'^(?:[ \t]*\*[ \t]*)?## (整租|合租)·([^·\n]+)·([^\n]+?)·(\d+)室(·房间)?\n+'
    r'(\d+) 室 (\d+) 厅 · (\d+(?:\.\d+)?)㎡ · ([^\n·]+) · ([^\n·]+?)(?: · [^\n]+)?\n+'
    r'([^\n]+)\n+\d+ 人关注 · 近30天带看\d+ 次 · (\d{4}-\d\d-\d\d)发布\n+'
    r'(\d+)元/月\n+出租方式：(整租|合租)(?=\n|$)', re.MULTILINE)
HEADER = re.compile(r'^.+ \((https://sh\.5i5j\.com/zufang/[^)\n]*)\)$',re.MULTILINE)


def extract(text):
    """Never join a partial heading to price, date or area from another listing."""
    for block in re.split(r'\n(?=[^\n]+ \(https?://)',text):
        match = HEADER.match(block)
        if not match:
            continue
        for card in CARD.finditer(block):
            mode,zone,name,beds,room,b,h,area,facing,floor,location,posted,rent,last=card.groups()
            if mode != last or beds != b or (mode=='合租') != bool(room):
                continue
            metro = re.fullmatch(r'(.+) · 距离地铁(.+?)(\d+)米',location)
            if (metro[1] if metro else location) != zone+' '+name:
                continue
            row=dict(name=name,date=posted,area=float(area),rent=int(rent),bedrooms=int(b),
                     halls=int(h),url=match[1],leaseMode=mode,floor=floor,facing=facing)
            if metro:
                row.update(station=metro[2],meters=int(metro[3]))
            if room:
                row['roomArea']=row['area']
            yield row


def checked(row):
    if not isinstance(row,dict):
        raise SourceError('公开摘录应为记录对象')
    mode = row['leaseMode']
    url = urlsplit(row['url'])
    if (url.scheme != 'https' or url.netloc != 'sh.5i5j.com' or not url.path.startswith('/zufang/')
            or not isinstance(row['name'],str) or not row['name'].strip()
            or date.fromisoformat(row['date']).isoformat()!=row['date']):
        raise SourceError('链接、项目名称或发布日期不符合我爱我家上海挂牌格式')
    if (type(row['bedrooms']) is not int or type(row['halls']) is not int
            or row['bedrooms'] < 1 or row['halls'] < 0
            or not all(type(v) in (int,float) and isfinite(v) and v>0 for v in (row['rent'],row['area']))):
        raise SourceError('租金、面积或户型无效')
    if mode=='合租':
        if (row.get('roomArea')!=row['area'] or row['bedrooms']<2 or 'totalArea' in row
                or not all(isinstance(row.get(k),str) and row[k] for k in ('facing','floor'))):
            raise SourceError('合租应明确标注房间面积、朝向与所在楼层')
    elif mode!='整租' or 'roomArea' in row or 'totalArea' in row:
        raise SourceError('租法与面积口径不一致')
    if 'station' in row or 'meters' in row:
        if (not isinstance(row.get('station'),str) or not row['station']
                or type(row.get('meters')) is not int or row['meters']<0):
            raise SourceError('地铁站名和距离必须同时存在')
    return row


def locate(row):
    places=build.PLACES.get(row['name'],())
    stop=None
    if 'station' in row:
        stop=build.STATIONS.get(row['station'])
        if stop is None:
            return None
        places=[p for p in places if build.km(p,stop)<=2.5]
    if len(places)==1:
        p=places[0]
        return p, dict(lng=p['lng'],lat=p['lat'],locationUrl='https://www.openstreetmap.org/'+p['osm'])
    if stop and row['meters']<=1500:
        return stop, dict(station=row['station'],meters=row['meters'])
    return None


def signature(r):
    return r['name'],r['date'],r['area'],r['rent']


def quote(r):
    key=(r['name'],r['date'],r['area'],r['bedrooms'],r['halls'],r['leaseMode'])
    return key+(r['facing'],r['floor']) if r['leaseMode']=='合租' else key


def archived(seen, prices):
    for r in build.indexed('listing_index'):
        seen.add(signature(r))
    whole=build.ROOT/'work'/'whole'/'five.jsonl'
    if whole.is_file():
        for line in whole.read_text(encoding='utf-8-sig').splitlines():
            if line:
                row=json.loads(line)
                prices[quote(row)].add(row['rent'])
    rooms=build.ROOT/'work'/'room_offers'/'5i5j.json'
    if rooms.is_file():
        for n,layout,facing,floor,area,rent,day,_,_,_ in build.read(rooms):
            b,h=re.fullmatch(r'(\d+)室(\d+)厅',layout).groups()
            prices[n,day,area,int(b),int(h),'合租',facing,floor].add(rent)
    for filename in ('whole_offers.json','room_offers.json'):
        path=build.DATA/'imports'/filename
        if path.is_file():
            for row in build.read(path):
                if row['source']==SOURCE:
                    seen.add(signature(row))
                    if row['leaseMode']=='合租':
                        seen.add((row['name'],row['month'],row['area'],row['rent']))


def convert(records, day, start, scope, log=None):
    if log is None:
        log=Counter()
    seen=set()
    prices=defaultdict(set)
    archived(seen,prices)
    raw=[checked(row) for row in records]
    for row in raw:
        prices[quote(row)].add(row['rent'])
    result=[]
    for row in sorted(raw,key=lambda x:x['date'],reverse=True):
        name,posted,area,rent=signature(row)
        b,h,mode=row['bedrooms'],row['halls'],row['leaseMode']
        shared=mode=='合租'
        key=(name,posted[:7] if shared else posted,area,rent)
        if not start.isoformat()<=posted<=day.isoformat():
            log['日期超限']+=1
            continue
        if len(prices[quote(row)])!=1:
            log['同日同户型价格冲突']+=1
            continue
        if key in seen or signature(row) in seen:
            log['来源内重复']+=1
            continue
        # These flags require review of the original area. Never infer a tenancy from a low price.
        if (build.review_area('我爱我家', name, area)
                or area>=100 and (b==1 or shared)
                or area>=60 and rent/area<30 or b==1 and area>=60 and rent/area<45
                or any(term in name for term in ('办公楼','写字楼','商铺','车位','非居住','商务酒店','商住楼'))):
            log['面积或用途待复核']+=1
            continue
        lo,hi=scope['priceRange']
        if area<scope['minArea'] or not lo<=rent/area<=hi:
            log['面积或单价超限']+=1
            continue
        location=locate(row)
        if not location:
            log['无法精确定位']+=1
            continue
        point,loc=location
        district=build.district(point['lng'],point['lat'])
        if not in_area(name,point,district,scope):
            log['区域排除']+=1
            continue
        evidence=(f'公开挂牌标题含合租房间，出租方式为合租，{b}室{h}厅的{row["facing"]}向房间标注{area}㎡。'
                  if shared else '同一挂牌标题和出租方式均标注整租，面积取整套。')
        note=f'按挂牌发布日统计，{b}室{h}厅。'
        if 'station' in row:
            note+=f'距{row["station"]}站{row["meters"]}米。'
        if shared:
            loc['roomArea']=area
        item=dict(source=SOURCE,name=name,district=district,kind='市场挂牌',date=posted,month=posted[:7],
                  area=area,rent=rent,price=round(rent/area,4),count=1,url=row['url'],
                  leaseMode=mode,areaBasis='房间面积' if shared else '整套面积',
                  evidence=evidence,note=note,bedrooms=b,halls=h,**loc)
        build.validate(item)
        seen.add(key)
        seen.add(signature(row))
        result.append(item)
    return result


def read_local(path, day, start, scope):
    data=Path(path).read_text(encoding='utf-8-sig')
    if path.suffix=='.jsonl':
        records=[json.loads(line) for line in data.splitlines() if line.strip()]
    elif path.suffix=='.txt':
        records=list(extract(data))
    else:
        raise SourceError('请使用 .txt 公开索引或 .jsonl 已核验摘录')
    if not records:
        raise SourceError('未找到完整的挂牌记录')
    return convert(records,day,start,scope)
