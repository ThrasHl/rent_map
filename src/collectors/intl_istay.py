"""iStay public Shanghai apartment cards, including display-price verification."""
from datetime import datetime, timedelta, timezone
import json
import re
from urllib.parse import urljoin

from lxml import html

from scripts import build
from .sources import SourceError

BASE = 'https://istay.cn'
INDEX = BASE+'/en/sh/apartments'
SOURCE = 'iStay'
PREFIX = 'self.__next_f.push('
SHANGHAI = timezone(timedelta(hours=8))


def listing_pages(doc):
    urls = []
    for href in doc.xpath('//a[@href]/@href'):
        if re.fullmatch('/en/sh/apartments/[a-z-]+', href):
            dest = urljoin(BASE,href)
            if dest not in urls:
                urls.append(dest)
    return urls


def products(doc):
    """Parse serialized public cards as text, never evaluate the scripts."""
    decoder = json.JSONDecoder()
    for body in doc.xpath('//script/text()'):
        if not body.startswith(PREFIX) or not body.endswith(')'):
            continue
        payload = json.loads(body[len(PREFIX):-1])
        if len(payload)!=2 or payload[0]!=1 or not isinstance(payload[1],str):
            continue
        data = payload[1]
        for match in re.finditer('"houseProduct":',data):
            record = decoder.raw_decode(data,match.end())[0]
            if isinstance(record,dict):
                yield record
        for match in re.finditer('"relatedProducts":',data):
            recommendations = decoder.raw_decode(data,match.end())[0]
            if isinstance(recommendations,dict):
                yield from recommendations['items']


def extract(text):
    doc = html.fromstring(text)
    amounts = {}
    for a in doc.xpath('//a[@href]'):
        link = a.get('href')
        if not link.startswith('/en/sh/product/'):
            continue
        amount = re.findall(r'¥([\d,]+)/mo',a.text_content())
        if len(amount)==1:
            amounts[link] = int(amount[0].replace(',',''))
    items = []
    for card in products(doc):
        product = '/en/sh/product/'+card['id']
        if (product not in amounts or not isinstance(card.get('district'),dict) or
            not isinstance(card.get('title'),dict) or 'zh' not in card['title']):
            continue
        nearest = card['nearestSubwayStation']
        items.append(dict(
            id=card['id'], title=card['title']['zh'], price=card['price'], size=card['size'],
            printed=amounts[product], housingType=card['housingType'], status=card['status'],
            district=card['district']['name'], updatedAt=card['updatedAt'], createdAt=card['createdAt'],
            nearestSubwayDistance=card['nearestSubwayDistance'], hallStyle=card['hallStyle'],
            nearestSubwayStation=nearest['zh'] if isinstance(nearest,dict) else None,
        ))
    if not items:
        raise SourceError('iStay 列表缺少可与展示价格交叉核对的挂牌')
    return {'items':items,'links':listing_pages(doc)}


REGIONS = {
    "Jing'an": '静安区', 'Pudong': '浦东新区', 'Pudong New Area': '浦东新区',
    'Huangpu':'黄浦区', 'Xuhui':'徐汇区', 'Hongkou':'虹口区', 'Putuo':'普陀区',
    'Changning':'长宁区', 'Minhang':'闵行区', 'Yangpu':'杨浦区', 'Baoshan':'宝山区',
    'Qingpu':'青浦区'
}
ROOMS = {1:'OneRoom',2:'TwoRoom',3:'ThreeRoom',4:'FourRoom'}
OMIT_DISTRICTS = {'jiading':'嘉定区','songjiang':'松江区','qingpu':'青浦区'}


def shanghai_date(value):
    stamp = datetime.fromisoformat(value)
    if stamp.tzinfo is None:
        raise SourceError('iStay 房源时间缺少时区')
    return stamp.astimezone(SHANGHAI).date()


def locate(name, region, station, meters):
    if station not in build.STATIONS or type(meters) not in (int,float) or meters<0:
        return None
    stop = build.STATIONS[station]
    matches = [p for p in build.PLACES.get(name,()) if build.district(p['lng'],p['lat'])==region
               and build.km(stop,p)<=2.5]
    if len(matches)==1:
        p=matches[0]
        return dict(lng=p['lng'],lat=p['lat'],precision='小区',
                    locationUrl='https://www.openstreetmap.org/'+p['osm'])
    if meters<=1500 and build.district(stop['lng'],stop['lat'])==region:
        return dict(station=station)
    return None


def convert(card,day,start,scope,list_url):
    if card['housingType']!='RentEntire' or card['status']!='Approved':
        return None
    region=REGIONS.get(card['district'])
    if not region or region in scope['exclude']:
        return None
    title=card['title']
    if not isinstance(title,str) or re.search('合租|分租|单间|主卧|次卧|仅租|只租|隔断|床位|室友|办公室|写字楼',title):
        return None
    match=re.fullmatch(r'(?:[^，]+站，)?([^，]+)，([1-9])居',title)
    if not match:
        return None
    name,rooms=match[1],int(match[2])
    if card['hallStyle']!=ROOMS.get(rooms,'FourMoreRoom'):
        return None
    rent,area=card['price'],card['size']
    if (type(rent) not in (int,float) or type(area) not in (int,float) or
        not rent==card['printed'] or not rent>0 or not area>=scope['minArea'] or
        (rooms==1 and area>=100) or area<rooms*8):
        return None
    lo,hi=scope['priceRange']
    if not lo<=rent/area<=hi:
        return None
    updated=shanghai_date(card['updatedAt'])
    if not start<=updated<=day or shanghai_date(card['createdAt'])>updated:
        return None
    stop=card['nearestSubwayStation']
    distance=card['nearestSubwayDistance']
    position=locate(name,region,stop,distance)
    if not position or not re.fullmatch(r'[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}',card['id']):
        return None
    when=updated.isoformat()
    row=dict(name=name,district=region,source=SOURCE,kind='市场挂牌',
             date=when,month=when[:7],url=BASE+'/en/sh/product/'+card['id'],listUrl=list_url,
             count=1,bedrooms=rooms,rent=rent,area=area,price=round(rent/area,4),
             leaseMode='整租',areaBasis='整套面积',
             note=f'上海时区更新日。页面标注距{stop}站 {distance} 米。'
                  +('按来源关联站点定位。' if 'station' in position else '按同区同名住宅定位。'),
             evidence='iStay 整租卡片 RentEntire，整套面积 size（㎡），人民币月租与展示金额一致。',
             **position)
    build.validate(row)
    return row


def rows_for_page(page,day,start,scope,url,seen):
    rows=[]
    for card in page['items']:
        row=convert(card,day,start,scope,url)
        if row is None:
            continue
        identity=(row['district'],row['name'],row['bedrooms'],row['area'],row['rent'])
        if row['url'] in seen or identity in seen:
            continue
        seen.update([row['url'],identity])
        rows.append(row)
    return rows


def collect(client,day,start,scope,pages):
    """Visit published category pages then related listings, never the restricted API."""
    categories=[INDEX]
    related=[]
    seen=set()
    for i in range(pages):
        if i<len(categories):
            url=categories[i]
        elif i-len(categories)<len(related):
            url=related[i-len(categories)]
        else:
            break
        page=extract(client.get(url))
        if i==0:
            categories.extend(link for link in page['links']
                              if OMIT_DISTRICTS.get(link.rsplit('/',1)[-1]) not in scope['exclude'])
        rows=rows_for_page(page,day,start,scope,url,seen)
        if i<len(categories):
            related.extend(row['url'] for row in rows)
        yield len(page['items']),rows
