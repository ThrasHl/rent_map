"""房天下上海移动公开整租挂牌。只读列表实际链接及其详情，按详情更新日归月。

read_local(path,day,start,scope) 输入为 UTF-8 JSON 数组，每项为本模块
extract_detail 生成的精简记录，含房源链接、区域、房源名、户型、租赁方式、
日期、建筑面积、列表租金、详情租金、费用明细租金及冲突标记。无经纪人信息。
"""
from datetime import date
from math import isfinite
import json
import re
from urllib.parse import urljoin

from scripts import build
from .sources import SourceError

BASE = 'https://m.fang.com'
INDEX = BASE+'/zf/sh/'
SOURCE = '房天下'
REGION = {'普陀':'普陀区','静安':'静安区','杨浦':'杨浦区','黄浦':'黄浦区','宝山':'宝山区',
          '长宁':'长宁区','虹口':'虹口区','徐汇':'徐汇区','闵行':'闵行区','浦东':'浦东新区',
          '松江':'松江区','嘉定':'嘉定区','青浦':'青浦区','金山':'金山区','奉贤':'奉贤区','崇明':'崇明区'}
PARTIAL = re.compile(r'合租|分租|拼租|隔断|床位|单间|租[一二两1-9]间|租一室|独立房间|出租.{0,4}间房|'
                     r'(?:主卧|次卧|卧室|房间).{0,5}(?:出租|招租|单租)|(?:出租|招租|单租).{0,5}(?:主卧|次卧|房间)|'
                     r'写字楼|商务中心|办公楼|厂房|商铺|办公室|租金面议|日租|月起')
DETAIL = re.compile(r'https://m\.fang\.com/zf/sh/\d+_\d+\.html')
NUMBER = re.compile(r'\d+(?:\.\d+)?')
LAYOUT = re.compile(r'(\d+)室(?:(\d+)厅)?(?:\d+卫)?')


def document(raw):
    from lxml import html
    return html.fromstring(raw)


def one(root, selector):
    values = root.xpath(selector)
    if len(values)!=1:
        raise SourceError('房天下页面字段缺失或重复，请核对 '+selector)
    return str(values[0]).strip()


def listing(html):
    tree = document(html)
    if '上海手机房天下' not in one(tree,'//title/text()'):
        raise SourceError('房天下非上海租房列表')
    cards=[]
    for a in tree.xpath('//a[@class="tongjihref"][@href]'):
        url=urljoin(BASE,a.get('href'))
        if not DETAIL.fullmatch(url):
            continue
        head='./div[@class="txt"]'
        layout=one(a,head+'/p[1]/text()').split()
        if len(layout)!=2 or layout[1]!='整租' or not LAYOUT.fullmatch(layout[0]):
            continue
        region, sep, name=one(a,head+'/p[2]/text()').partition(' - ')
        amount=one(a,head+'/div[@class="price"]/em/text()')
        title=one(a,head+'/div[@class="tit-h3"]/h3/text()')
        if not sep or region not in REGION or not name or not NUMBER.fullmatch(amount):
            continue
        if PARTIAL.search(title+name):
            continue
        cards.append(dict(region=region,name=name,listRent=float(amount),listLayout=layout[0],url=url))
    if not cards:
        raise SourceError('房天下未读取到有效整租卡片，检查列表结构')
    links=[]
    for a in tree.xpath('//a[@href]'):
        url=urljoin(BASE,a.get('href'))
        if re.fullmatch(r'https://m\.fang\.com/zf/sh/p[0-9]+/',url) and url not in links:
            links.append(url)
    return cards,links


def extract_detail(html,card):
    tree = document(html)
    if '上海手机房天下' not in one(tree,'//title/text()'):
        raise SourceError('房天下详情非上海租赁页')
    section='//section[@class="xqItems xqCard zf"]'
    mode=one(tree,section+'/ul/li[1]/div/p/text()')
    if mode!='整租':
        return None
    rent=one(tree,section+'/div[@class="zf-price"]/div/div[@class="num"]/text()')
    fee=one(tree,'//section[div/h2="费用明细"]//div[p="租金(元/月)"]/div[@class="b"]/text()')
    if not NUMBER.fullmatch(rent) or not NUMBER.fullmatch(fee):
        return None
    layout=one(tree,section+'/ul/li[1]/div/div/text()')
    area=one(tree,section+'/ul/li[2]/div[p="面积"]/div/text()')
    if not area.endswith('㎡') or not NUMBER.fullmatch(area[:-1]):
        return None
    name=one(tree,section+'//div[@class="lp-name"]/span/text()')
    if name!=card['name']:
        return None
    updated=one(tree,section+'/p[@class="time"]/text()')
    if not re.fullmatch(r'\d{4}-\d\d-\d\d更新',updated):
        return None
    district=one(tree,'//div[@class="xq-crumbs-b"]/a[2]/text()')
    if district!=card['region']+'租房':
        return None
    description=one(tree,'//meta[@name="Description"]/@content')
    if '整租出租,面积'+area not in description or name not in description:
        return None
    title=one(tree,section+'/h1/text()')
    details=''.join(tree.xpath('//div[@class="fymsInfo"]//text()'))
    conflict=bool(PARTIAL.search(title+' '+description+' '+details))
    return dict(card,layout=layout,area=float(area[:-1]),rent=float(rent),fee=float(fee),
                date=updated[:-2],mode=mode,conflict=conflict)


def locate(card,scope):
    district=REGION.get(card['region'])
    if not district or district in scope['exclude']:
        return
    points=[p for p in build.PLACES.get(card['name'],()) if build.district(p['lng'],p['lat'])==district]
    if len(points)!=1:
        return
    p=points[0]
    if scope['excludeLingang'] and ('临港' in card['name'] or
            district=='浦东新区' and build.south_of_river(p['lng'],p['lat'])):
        return
    return p


def convert(item,day,start,scope):
    if item['mode']!='整租' or item['conflict'] is not False or PARTIAL.search(item['name']):
        return
    p=locate(item,scope)
    if (not p or not DETAIL.fullmatch(item['url']) or
            not re.fullmatch(r'https://m\.fang\.com/zf/sh/(?:p[0-9]+/)?',item['listUrl'])):
        return
    stamp=date.fromisoformat(item['date'])
    if stamp.isoformat()!=item['date'] or not start<=stamp<=day:
        return
    area,rent=item['area'],item['rent']
    if any(type(x) not in (int,float) or not isfinite(x) or x<=0 for x in (rent,area,item['fee'],item['listRent'])):
        return
    if rent!=item['listRent'] or rent!=item['fee']:
        return
    layout=LAYOUT.fullmatch(item['layout'])
    summary=LAYOUT.fullmatch(item['listLayout'])
    if not layout or not summary or layout.groups()!=summary.groups():
        return
    rooms=int(layout[1])
    if rooms<1 or (rooms==1 and area>=100):
        return
    lo,hi=scope['priceRange']
    if area<scope['minArea'] or not lo<=rent/area<=hi:
        return
    row=dict(name=item['name'],district=REGION[item['region']],lng=p['lng'],lat=p['lat'],
             precision='小区',locationUrl='https://www.openstreetmap.org/'+p['osm'],
             source=SOURCE,url=item['url'],listUrl=item['listUrl'],kind='市场挂牌',
             month=item['date'][:7],date=item['date'],area=area,rent=rent,count=1,
             price=round(rent/area,4),leaseMode='整租',areaBasis='整套面积',
             note='房天下上海移动端整租挂牌，按详情更新日归月。按同区唯一同名住宅定位。',
             evidence=f"列表与详情均标整租，{item['layout']}，详情及摘要同为{area:g}㎡。列表、详情及费用明细月租均为{rent:g}元。")
    build.validate(row)
    return row


def read_local(path,day,start,scope):
    items=json.loads(path.read_text(encoding='utf-8-sig'))
    if not isinstance(items,list):
        raise SourceError('房天下摘录须为列表')
    return [r for item in items if (r:=convert(item,day,start,scope))]


def extracted_pages(client,scope,pages):
    queue=[INDEX]
    visited=set()
    for i in range(pages):
        if i>=len(queue):
            return
        url=queue[i]
        cards,links=listing(client.get(url))
        if i==0:
            queue.extend(links)
        observed=[]
        for card in cards:
            if card['url'] in visited or not locate(card,scope):
                continue
            visited.add(card['url'])
            rec=extract_detail(client.get(card['url']),dict(card,listUrl=url))
            if rec is not None:
                observed.append(rec)
        yield len(cards),observed


def collect(client,day,start,scope,pages):
    for count,items in extracted_pages(client,scope,pages):
        yield count,[r for item in items if (r:=convert(item,day,start,scope))]
