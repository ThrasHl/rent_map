"""ChinaHomeRent Shanghai whole-unit listings.

Use the observation date only. The date badges cycle with listing order, so they
are unsuitable for reconstructing the day a listing was posted or changed.
"""
import re
from urllib.parse import urljoin
from lxml import html

from scripts import build
from .sources import SourceError

BASE='https://www.chinahomerent.com'
INDEX=BASE+'/index.asp?city=shanghai'
SOURCE='ChinaHomeRent'


def field(node, key):
    els=node.xpath('.//*[@class=$key]',key=key)
    return ' '.join(els[0].text_content().split()) if len(els)==1 else ''


def card_row(node,day,scope,url):
    title=node.xpath('.//*[@class="property-title"]/a')
    addresses=node.xpath('.//meta[@itemprop="url"]/@content')
    floors=node.xpath('.//*[@itemprop="floorSize"]/text()')
    if len(title)!=1 or len(addresses)!=1 or len(floors)!=1:
        return None
    link=addresses[0]
    if not link.startswith(BASE+'/rentals/shanghai/') or urljoin(BASE,title[0].get('href',''))!=link:
        return None
    heading=title[0].get('title','')
    if not heading.endswith(' – Shanghai Apartment for Rent') or field(node,'property-location')!='Shanghai':
        return None
    name=field(node,'property-subtitle')
    if not name or re.search(r'合租|分租|只租|单间|主卧|次卧|室友|床位|隔断|写字楼|办公|'
                             r'\b(?:shared|sharing|roommate|room for rent|per room|office)\b',
                             node.text_content()+' '+heading,re.I):
        return None
    amount=re.fullmatch(r'¥([0-9]{1,3}(?:,[0-9]{3})*)',field(node,'price-main'))
    floor=re.fullmatch(r'([0-9]+(?:\.[0-9]+)?) m²',floors[0].strip())
    layout=re.search(r'\b([1-9]) Bed · (\d) Living · ([1-9]) Bath\b',field(node,'property-facts'))
    if not amount or not floor or not layout or field(node,'price-period')!='/mo':
        return None
    area=float(floor[1])
    rent=int(amount[1].replace(',',''))
    rooms,halls,baths=map(int,layout.groups())
    if area<max(scope['minArea'],rooms*8) or (rooms==1 and area>=100):
        return None
    low,high=scope['priceRange']
    if area<=0 or not low<=rent/area<=high:
        return None
    points=build.PLACES.get(name,())
    if len(points)!=1:
        return None
    p=points[0]
    district=build.district(p['lng'],p['lat'])
    if not district or district in scope['exclude']:
        return None
    if scope['excludeLingang'] and ('临港' in name or district=='浦东新区' and build.south_of_river(p['lng'],p['lat'])):
        return None
    date=day.isoformat()
    row=dict(name=name,district=district,lng=p['lng'],lat=p['lat'],precision='小区',
             locationUrl='https://www.openstreetmap.org/'+p['osm'],source=SOURCE,
             url=link,listUrl=url,month=date[:7],date=date,kind='市场挂牌',count=1,
             leaseMode='整租',areaBasis='整套面积',rent=rent,area=area,price=round(rent/area,4),
             bedrooms=rooms,halls=halls,bathrooms=baths,
             evidence='上海整套公寓挂牌 Apartment for Rent，按同一卡片 ¥/mo 与整套 m² 计价，室厅卫完整。',
             note='公开在租快照按上海采集日归月。列表日期标签呈循环规律，不据此回填历史。仅采用全市唯一同名住宅。')
    build.validate(row)
    return row


def parse(text,day,scope,url,seen):
    doc=html.fromstring(text)
    nodes=doc.xpath('//*[@class="property-card"]')
    if not nodes or not doc.xpath('//*[@class="property-card"]//*[@itemprop="floorSize"]'):
        raise SourceError('ChinaHomeRent 上海列表卡片或面积字段变化')
    out=[]
    for node in nodes:
        row=card_row(node,day,scope,url)
        if row is None:
            continue
        key=(row['name'],row['area'],row['rent'],row['bedrooms'],row['halls'])
        if row['url'] in seen or key in seen:
            continue
        seen.update([row['url'],key])
        out.append(row)
    nxt=doc.xpath('//a[@rel="next"]/@href')
    if nxt and (len(nxt)!=1 or not re.fullmatch(r'\?search=&city=shanghai&page=[0-9]+',nxt[0])):
        raise SourceError('ChinaHomeRent 下一页结构变化')
    return len(nodes),out,urljoin(url,nxt[0]) if nxt else None


def collect(client,day,start,scope,pages):
    url=INDEX
    visited=set()
    seen=set()
    for _ in range(pages):
        if not url:
            break
        if url in visited:
            raise SourceError('ChinaHomeRent 分页重复')
        visited.add(url)
        count,rows,url=parse(client.get(url),day,scope,url,seen)
        yield count,rows
