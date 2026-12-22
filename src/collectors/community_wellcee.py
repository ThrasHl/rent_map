"""唯心所寓公开住宅整租卡片。仅限个人本地使用。只按采集日留样。

目录和详情中的 datePosted 为动态页面时间，不能推定为发布日。
可见详情明确写明 ㎡。其 JSON-LD floorSize.unitCode 与页面单位冲突，
只核对两处面积数值是否相同，按可见房源卡片中的平方米计算。
不保存用户身份、发布文案、精确门牌或站点返回的经纬度。

read_local 另接收人工复核的搜索索引快照，UTF-8 JSON 的 checked 为
检索日，rows 中每条含 URL、索引年龄、行政区、整租方式、卡片和详情
各自的居室数及月租、完整面积单位、小区原名或原文标注的近邻地铁站。
这些摘录只能证明整段在一个月内的索引可见报价，不能反推具体挂牌日。

"""
from datetime import date,timedelta
import json
import re
from urllib.parse import urljoin

from lxml import html

from scripts import build
from scripts.market import DISTRICTS
from .sources import SourceError

BASE = 'https://www.wellcee.com'
INDEX = BASE+'/cn/rent-apartment/shanghai/list'
SOURCE = 'Wellcee 唯心所寓'
_DETAIL = re.compile(r'/cn/rent-apartment/([0-9]+)')
_DISTRICT = re.compile(r'/cn/rent-apartment/shanghai/list\?cityId=\d+&districtIds=\d+')
_CASH = re.compile(r'(\d+(?:\.\d+)?) RMB/月')
_AREA = re.compile(r'(\d+(?:\.\d+)?)㎡')
_NOT_HOME = re.compile(r'合租|分租|单间|主卧出租|次卧|出租主卧|转租主卧|主卧转租|只租|室友|一间|仅租|床位|隔断|办公|写字楼|日租|周租|短租|车库|佣金|中介费|合住|独立房间|公用|共用|拼租|非整租|不整租|roommate|flatmate|shared room|single room', re.I)
_SPACES = re.compile(r'(\d+(?:\.\d+)?)\s*(?:平方米|㎡|平米|平|m²|m2)', re.I)


def _json(tree, kind):
    raw=tree.xpath('//script[@type="application/ld+json"]/text()')
    if len(raw)!=1:
        raise SourceError('唯心所寓公开结构化标签变化')
    data=json.loads(raw[0])
    if data['@type']!=kind:
        raise SourceError('唯心所寓页面类型变化')
    return data


def _money(node):
    values=[m[1] for t in node.xpath('.//span/text()') if (m:=_CASH.fullmatch(t.strip()))]
    if len(values)!=1:
        return None
    n=float(values[0])
    return n if n>0 else None


def _attr(tree,key):
    matches=tree.xpath('//span[text()=$key]/following-sibling::span[1]/text()',key=key)
    if len(matches)!=1:
        return None
    return matches[0].strip()


def listing(page,scope):
    tree=html.fromstring(page)
    data=_json(tree,'ItemList')
    ads=data['itemListElement']
    nodes=tree.xpath('//a[@class="block no-underline" and @href]')
    if not ads or not len(ads)==len(nodes)==int(data['numberOfItems']):
        raise SourceError('唯心所寓列表数与卡片数不一致')
    entries=[]
    for node,record in zip(nodes,ads):
        m=_DETAIL.fullmatch(node.get('href'))
        ad=record['item']
        if (not m or ad['@type']!='RealEstateListing' or ad['address']['addressLocality']!='上海'
                or ad['url']!=BASE+'/cn/rent-apartment/shanghai/'+m[1]):
            raise SourceError('唯心所寓列表与详情编号不符')
        offer=ad['offers']
        rent=_money(node)
        if (not rent or offer['priceCurrency']!='CNY' or offer['availability']!='https://schema.org/InStock'
                or float(offer['price'])!=rent or offer['url']!=ad['url']):
            continue
        tags=node.xpath('.//span[@class="text-[#666]"]/text()')
        if len(tags)!=1:
            raise SourceError('唯心所寓列表的行政区和小区标签变化')
        region,space,name=tags[0].strip().partition(' ')
        district=DISTRICTS.get(region)
        if not space or not district or district in scope['exclude'] or len(name)<3:
            continue
        places=[p for p in build.PLACES.get(name,()) if build.district(p['lng'],p['lat'])==district]
        if len(places)!=1:
            continue
        p=places[0]
        if scope['excludeLingang'] and ('临港' in name or (district=='浦东新区' and build.south_of_river(p['lng'],p['lat']))):
            continue
        entries.append((urljoin(INDEX,node.get('href')),rent,region,p))
    links=[]
    for node in tree.xpath('//a[@href]'):
        href=node.get('href')
        if not _DISTRICT.fullmatch(href):
            continue
        district=DISTRICTS.get(node.text_content().strip().removesuffix('租房'))
        if district and district not in scope['exclude']:
            links.append(urljoin(INDEX,href))
    return len(ads),entries,list(dict.fromkeys(links))


def extract(page,entry,day):
    link,rent,region,p=entry
    tree=html.fromstring(page)
    item=_json(tree,'RealEstateListing')
    if item['url']!=link:
        raise SourceError('唯心所寓详情编号变化')
    if _attr(tree,'类型')!='整租/长租':
        return None
    if _NOT_HOME.search(item['description']):
        return None
    a=item['address']
    if (a['addressLocality']!='上海' or a['addressRegion']!=region
            or a['streetAddress']!=p['name']):
        return None
    offer=item['offers']
    if (offer['priceCurrency']!='RMB' or offer['availability']!='https://schema.org/InStock'
            or rent!=float(offer['price']) or _money(tree)!=rent or offer['url']!=link):
        return None
    m=_AREA.fullmatch(_attr(tree,'面积') or '')
    if not m or not item['floorSize'].get('value'):
        return None
    area=float(m[1])
    if area<=0 or area!=float(item['floorSize']['value']):
        return None
    if any(float(v)!=area for v in _SPACES.findall(item['description'])):
        return None
    if any(float(v)!=rent for v in re.findall(r'(\d+(?:\.\d+)?)\s*(?:元|RMB)?[/／]月',item['description'])):
        return None
    if area>=100 and str(item['numberOfRooms'])=='1':
        return None
    return dict(name=p['name'],district=DISTRICTS[region],lng=p['lng'],lat=p['lat'],
                locationUrl='https://www.openstreetmap.org/'+p['osm'],
                source=SOURCE,url=link,kind='市场挂牌',date=day.isoformat(),month=day.isoformat()[:7],
                leaseMode='整租',areaBasis='整套面积',area=area,rent=rent,price=round(rent/area,4),count=1,
                evidence='详情明确为整租/长租。按网页标注的平方米和人民币月租计算，列表、详情的报价与房源编号一致。',
                note='个人研究用公开挂牌快照，按采集日归月。详情页结构化面积单位标识冲突，采用可见面积栏的㎡，两处数字一致。')


def collect(client,day,start,scope,pages):
    queue=[INDEX]
    seen=set()
    for i in range(pages):
        if not queue:
            break
        url=queue.pop(0)
        n,entries,links=listing(client.get(url),scope)
        if not i:
            queue.extend(links)
        rows=[]
        for entry in entries:
            if entry[0] in seen:
                continue
            seen.add(entry[0])
            row=extract(client.get(entry[0]),entry,day)
            if row:
                row['listUrl']=url
                rows.append(row)
        yield n,rows


def read_local(path,day,start,scope):
    """Validate both the indexed card and unit detail, retaining month precision."""
    payload=json.loads(path.read_text(encoding='utf-8-sig'))
    if not isinstance(payload,dict) or set(payload)!={'checked','rows'}:
        raise SourceError('唯心所寓索引应含 checked 和 rows')
    checked=date.fromisoformat(payload['checked'])
    if checked>day or checked.isoformat()!=payload['checked'] or checked.day==1:
        raise SourceError('索引检索日未通过核验')
    first=checked.replace(day=1)
    last=checked-timedelta(days=1)
    if first<start:
        return []
    if not isinstance(payload['rows'],list) or not payload['rows']:
        raise SourceError('索引摘录须为非空数组')
    result=[]
    seen=set()
    for row in payload['rows']:
        required={'url','age','region','mode','cardBedrooms','bedrooms','cardRent','rent','area'}
        if not isinstance(row,dict) or not required<=row.keys() or set(row)-required not in ({'name'},{'station','stationLabel'}):
            raise SourceError('唯心所寓索引字段不完整')
        url=row['url']
        if not url.startswith(BASE) or not _DETAIL.fullmatch(url[len(BASE):]) or url in seen:
            raise SourceError('索引地址无效或重复')
        seen.add(url)
        age=row['age']
        if age=='last week':
            if checked.day<15:
                continue
        elif age=='yesterday':
            if checked.day<3:
                continue
        elif m:=re.fullmatch(r'([2-6]) days ago',age):
            if checked.day<=int(m[1])+1:
                continue
        else:
            continue
        if row['mode']!='整租/长租':
            continue
        rent,bedrooms=row['rent'],row['bedrooms']
        if not all(build.area_basis.positive(row[k]) for k in ('rent','cardRent')):
            continue
        if not all(type(row[k])==int and row[k]>0 for k in ('bedrooms','cardBedrooms')):
            continue
        if rent!=row['cardRent'] or bedrooms!=row['cardBedrooms']:
            continue
        m=re.fullmatch(r'(\d+(?:\.\d+)?)(㎡|m²)',row['area'])
        if not m:
            continue
        area=float(m[1])
        if area<=0 or (bedrooms==1 and area>=100):
            continue
        d=DISTRICTS.get(row['region'])
        if not d or d in scope['exclude']:
            continue
        if 'name' in row:
            name=row['name']
            if len(name)<3:
                continue
            places=[p for p in build.PLACES.get(name,()) if build.district(p['lng'],p['lat'])==d]
            if len(places)!=1:
                continue
            point=places[0]
            where=dict(lng=point['lng'],lat=point['lat'],locationUrl='https://www.openstreetmap.org/'+point['osm'])
        else:
            station=row['station']
            if station not in build.STATIONS or row['stationLabel'] not in (station+'地铁站',station+'站'):
                continue
            point=build.STATIONS[station]
            if build.district(point['lng'],point['lat'])!=d:
                continue
            where=dict(station=station)
            name=station+'站附近'
        if scope['excludeLingang'] and ('临港' in name or (d=='浦东新区' and build.south_of_river(point['lng'],point['lat']))):
            continue
        obs=dict(source=SOURCE,url=url,district=d,kind='市场挂牌',leaseMode='整租',areaBasis='整套面积',
                 name=name,month=first.isoformat()[:7],observedWithin=[first.isoformat(),last.isoformat()],
                 count=1,rent=rent,area=area,price=round(rent/area,4),bedrooms=bedrooms,
                 evidence='公开索引标题与详情月租和卧室数一致，类型明确标示整租/长租，按详情平方米面积计价。',
                 note=f'{checked.isoformat()} 检索时公开索引标注 {age}。仅确定月内可见，不假设挂牌日。个人研究用。',
                 **where)
        build.validate(obs)
        result.append(obs)
    return result
