"""上海中原地产公开检索索引摘录的离线解析器，不发起站点请求。

read_local(path,day,start,scope) 读取以下两种 UTF-8 输入。
1. 单个 .txt 文件是公开检索返回的列表文本。每页首行以原始页面 URL 括号结束，
   每套以“#### ”标题开始，下面是小区与区名、户型面积、站距、更新日和月租。
2. 单个 .json 文件是 extract(text) 输出的事实数组。只保留价格、地点、户型、
   日期、链接和标题判定，不向前端提供联系人或原始广告文本。
"""
from collections import defaultdict
from datetime import date
import json
import math
import re

from scripts import build, area_basis
from .sources import SourceError

BASE = 'https://sh.centanet.com'
SOURCE = '上海中原地产'
REGION = {'普陀':'普陀区','静安':'静安区','杨浦':'杨浦区','黄浦':'黄浦区','宝山':'宝山区',
          '长宁':'长宁区','虹口':'虹口区','徐汇':'徐汇区','闵行':'闵行区','浦东':'浦东新区',
          '松江':'松江区','嘉定':'嘉定区','青浦':'青浦区','金山':'金山区','奉贤':'奉贤区','崇明':'崇明区'}
URL = r'https://sh\.centanet\.com/zufang(?:-ditie)?/[^()\s]*'
HEAD = re.compile(r'^.*?\(('+URL+r')\)\s*$',re.M)
ADDRESS = re.compile(r'(.+?) (普陀|静安|杨浦|黄浦|宝山|长宁|虹口|徐汇|闵行|浦东)-[^\s]+(?:\s+.*)?')
LAYOUT = re.compile(r'(\d+)室(?:(\d+)厅)?')
SIZE = re.compile(r'(\d+室(?:\d+厅)?) (\d+(?:\.\d+)?)平 [^。…]*? 整租(?: \d{4}年)?')
TRAIN = re.compile(r'距(\d+号线|浦江线)?([^距\d\s]+?站)(\d+)米')
LINES = {line['name']:line['id'] for line in build.read('metro.json')['lines']}
BUSINESS = re.compile(r'写字楼|商务中心|创意园|办公|商铺|车库|车位|企业中心|商务大厦|厂房|'
                      r'软件园|产业园|大酒店|展讯中心|工作室|店铺|公司注册|酒店宾馆|门面|仓库')
PARTIAL = re.compile(r'合租|共租|同住|分租|拼租|隔断|床位|宿舍|单间|自住|合住|群租|房东住|'
                     r'租.{0,5}(?:间|主卧|次卧|卧室|房间)|主卧出租|次卧出租|只租|独卫|租半套|'
                     r'住一间|一间房|两间房|限女|限男|男女不限|找室友|短租|日租|月起|使用权')
SINGLE = '各租的只有一间房'


def extract(text):
    """Parse complete, contiguous cards; omit snippet fragments and search highlights."""
    pages=list(HEAD.finditer(text))
    for index,head in enumerate(pages):
        page=text[head.end():pages[index+1].start() if index+1<len(pages) else None]
        for part in re.split(r'^#### ',page,flags=re.M)[1:]:
            lines=[line.strip() for line in part.splitlines() if line.strip()]
            if len(lines)<5 or not lines[0] or '...' in lines[0] or '…' in lines[0]:
                continue
            address=ADDRESS.fullmatch(lines[1])
            size=SIZE.fullmatch(lines[2])
            if not address or not size or '...' in lines[2] or '合租' in lines[2]:
                continue
            k=3 if lines[3].endswith('更新') else 4
            if len(lines)<=k+1 or not re.fullmatch(r'\d{4}/\d\d/\d\d更新',lines[k]):
                continue
            if not re.fullmatch(r'\d+元/月',lines[k+1]):
                continue
            tags=lines[3] if k==4 else ''
            if any(token in tags for token in ('更新','...','元/月','####','关注','对比')):
                continue
            name,region=address.groups()
            title=lines[0]
            if BUSINESS.search(name+title) or '...' in name:
                continue
            if PARTIAL.search(title+name+tags) and title!=SINGLE:
                continue
            item=dict(url=head[1],name=name,region=region,layout=size[1],area=float(size[2]),
                      mode='整租',date=lines[k][:-2].replace('/','-'),rent=int(lines[k+1][:-3]),
                      headline='仅一间' if title==SINGLE else '无冲突')
            train=TRAIN.search(tags)
            if train:
                line,station,meters=train.groups()
                item.update(station=station if station in build.STATIONS else station[:-1],meters=int(meters))
                if line:
                    if line not in LINES:
                        continue
                    item['line']=LINES[line]
            yield item


def locate(item,scope):
    city=REGION[item['region']]
    if city in scope['exclude']:
        return
    def local(point):
        return build.district(point['lng'],point['lat'])==city
    stop=build.STATIONS.get(item.get('station'))
    if 'station' in item:
        if not stop or ('line' in item and item['line'] not in stop['lines']):
            return
        if type(item['meters'])!=int or item['meters']<0:
            return
    points=[p for p in build.PLACES.get(item['name'],()) if local(p)]
    if len(points)==1 and (not stop or build.km(points[0],stop)<=2.5):
        p=points[0]
        result=dict(lng=p['lng'],lat=p['lat'],precision='小区',
                    locationUrl='https://www.openstreetmap.org/'+p['osm'])
    elif stop and 'line' in item and local(stop) and item['meters']<=1500:
        p=stop
        result=dict(station=item['station'],precision='站点')
    else:
        return
    if scope['excludeLingang'] and ('临港' in item['name'] or
            city=='浦东新区' and build.south_of_river(p['lng'],p['lat'])):
        return
    if stop:
        result.update(nearStation=item['station'],meters=item['meters'])
    return result


def review():
    """Keep existing rejected observations rejected even when reposted on another list."""
    keys=set()
    legacy=build.ROOT/'work'/'verified_more'/'review.txt'
    if legacy.is_file():
        keys.update((name,day,area,rent) for name,area,rent,day,title,_ in build.read(legacy)
                    if title!=SINGLE)
    if (build.DATA/'area_review.json').is_file():
        keys.update((r['name'],r['date'],r['area'],r['rent']) for r in build.read('area_review.json')
                    if r['source']==SOURCE and r['leaseMode']=='非住宅')
    return keys


def convert(item,day,start,scope,blocked):
    area,rent,stamp=item['area'],item['rent'],item['date']
    if not re.fullmatch(URL,item['url']) or item['mode']!='整租' or item['headline'] not in ('无冲突','仅一间'):
        return
    if any(type(x) not in (float,int) or not math.isfinite(x) or x<=0 for x in (rent,area)):
        return
    when=date.fromisoformat(stamp)
    if when.isoformat()!=stamp or not start<=when<=day:
        return
    layout=LAYOUT.fullmatch(item['layout'])
    if not layout or int(layout[1])<1:
        return
    name=item['name']
    if BUSINESS.search(name) or PARTIAL.search(name) or (name,stamp,area,rent) in blocked:
        return
    geo=locate(item,scope)
    if not geo:
        return
    row=dict(source=SOURCE,kind='市场挂牌',name=name,district=REGION[item['region']],
             url=item['url'],date=stamp,month=stamp[:7],count=1,rent=rent,**geo)
    row['note']='上海中原地产公开索引，按挂牌更新日归月。'
    row['note']+=f"按原文距{item['station']}站{item['meters']}米定位。" if 'station' in geo else '按同区唯一同名小区定位。'
    if item['headline']=='仅一间':
        if int(layout[1])<2 or layout[2] is None:
            return
        row.update(leaseMode='合租',totalArea=area,bedrooms=int(layout[1]),halls=int(layout[2]),
                   evidence=f"标题明确仅租一间，按{item['layout']}总面积{area:g}㎡折算。")
        area_basis.unit_price(row,scope['hallWeight'])
    else:
        if int(layout[1])==1 and not 15<=area<100:
            return
        if rent/area<35:
            return
        row.update(leaseMode='整租',areaBasis='整套面积',area=area,price=round(rent/area,4),
                   evidence=f"同一挂牌卡片明确整租，{item['layout']}，{area:g}㎡，{rent:g}元/月。")
    lo,hi=scope['priceRange']
    if not lo<=row['price']<=hi or row['area']<scope['minArea']:
        return
    build.validate(row)
    return row


def read_local(path,day,start,scope):
    text=path.read_text(encoding='utf-8-sig')
    if path.suffix=='.json':
        items=json.loads(text)
    elif path.suffix=='.txt':
        items=list(extract(text))
    else:
        raise SourceError('上海中原索引仅支持 .txt 或 .json')
    if not isinstance(items,list) or not items:
        raise SourceError('上海中原未发现完整公开挂牌摘录')
    blocked=review()
    # Reject conflicting scopes before price filtering, so an implausibly priced
    # room can never leave its whole-flat duplicate behind.
    modes=defaultdict(set)
    def quote(x):
        return x['region'],x['name'],x['date'][:7],x['area'],x['rent']
    for item in items:
        modes[quote(item)].add(item['headline'])
    groups={}
    for item in sorted(items,key=lambda x:x['date'],reverse=True):
        key=quote(item)
        if len(modes[key])!=1 or key in groups:
            continue
        row=convert(item,day,start,scope,blocked)
        if row:
            groups[key]=row
    return list(groups.values())
