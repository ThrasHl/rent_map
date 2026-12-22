"""相寓上海公开整租与合租列表。

只读取两种公开列表首页，不跟随详情页、筛选页跳转，不调用 /api/。
read_local 接收带日期的网页存档 YYYY-MM-DD.html，文件名为实际采集日。
日期是可见日。没有披露发布日期，不能倒填至先前月份。
"""
from datetime import date
from html.parser import HTMLParser
import json
from math import isfinite
import re

from scripts import build
from .sources import SourceError

BASE = 'https://sh.meethome.com'
PAGES = {'/newHouse/type2': (2, '合租'), '/newHouse/type1': (1, '整租')}
DISTRICTS = {
    '静安': '静安区', '徐汇': '徐汇区', '黄浦': '黄浦区', '长宁': '长宁区',
    '普陀': '普陀区', '杨浦': '杨浦区', '虹口': '虹口区', '浦东新区': '浦东新区',
    '闵行': '闵行区', '宝山': '宝山区', '金山': '金山区', '嘉定': '嘉定区',
    '松江': '松江区', '青浦': '青浦区', '奉贤': '奉贤区', '崇明': '崇明区',
}


class ListingPage(HTMLParser):
    """Read only visible cards, their structured links and the page's listing data."""
    def __init__(self):
        super().__init__()
        self.cards = {}
        self.item = None
        self.script = None
        self.state = None
        self.items = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'a':
            path = attrs.get('href','').partition('?')[0]
            if re.fullmatch(r'/view/\d+', path):
                if path in self.cards:
                    raise SourceError('相寓列表中同一房间编号重复')
                self.item = path
                self.cards[path] = ''
        if tag == 'script':
            if attrs.get('id') == '__NEXT_DATA__' and attrs.get('type') == 'application/json':
                self.script = 'state'
            elif attrs.get('type') == 'application/ld+json':
                self.script = 'ld'

    def handle_data(self, data):
        if self.script == 'state':
            if self.state is not None:
                raise SourceError('相寓列表出现重复数据块')
            self.state = json.loads(data)['props']['pageProps']
        elif self.script == 'ld':
            block = json.loads(data)
            if block['@type'] == 'ItemList':
                if self.items is not None:
                    raise SourceError('相寓列表出现多个房源集合')
                self.items = block['itemListElement']
        elif self.item:
            self.cards[self.item] += data

    def handle_endtag(self, tag):
        if tag == 'a':
            self.item = None
        elif tag == 'script':
            self.script = None


def locate(name, district, subways):
    points = [p for p in build.PLACES.get(name, ())
              if build.district(p['lng'], p['lat']) == district]
    stop = None
    distance = None
    if subways:
        # The visible card refers to the first station. Keep that walk distance.
        first = subways[0]
        stop = build.STATIONS.get(first['subwayStationName'])
        distance = first['walkDistance']
        if stop:
            points = [p for p in points if build.km(p, stop) <= 2.5]
    if len(points) == 1:
        point = points[0]
        loc = dict(lng=point['lng'], lat=point['lat'],
                   locationUrl='https://www.openstreetmap.org/'+point['osm'])
    elif stop and type(distance) is int and 0 < distance <= 1500:
        point, loc = stop, dict(station=stop['name'], meters=distance)
    else:
        return None
    return point, loc


def in_area(name, point, district, scope):
    area = build.district(point['lng'], point['lat'])
    return bool(area and area not in scope['exclude'] and district not in scope['exclude']
                and not (scope['excludeLingang'] and ('临港' in name or
                     area == '浦东新区' and build.south_of_river(point['lng'],point['lat']))))


def parse_page(raw, day, scope, expected_path=None):
    page = ListingPage()
    page.feed(raw)
    page.close()
    state, items = page.state, page.items
    if not state or not items or not state['houseList'] or state['cityCode'] != 'sh' or state['host'] != 'sh.meethome.com':
        raise SourceError('相寓上海公开列表缺失或格式变化')
    path = state['path']
    if path not in PAGES or expected_path and path != expected_path:
        raise SourceError('相寓列表路径与请求不一致')
    kind, mode = PAGES[path]
    if state['handledParams']['type'] != str(kind) or len(items) != len(state['houseList']) or len(page.cards) != len(items):
        raise SourceError('相寓出租方式或房源条数不一致')
    rows = []
    for item, offer in zip(items, state['houseList']):
        name, room = offer['estateName'], offer['roomName']
        bedrooms, halls = offer['fewRoom'], offer['fewHall']
        area, rent = offer['area'], offer['rentPrice']
        if (type(offer['id']) is not int or offer['id'] <= 0 or offer['rentType'] != kind
                or type(bedrooms) is not int or type(halls) is not int or halls < 0
                or not isinstance(name, str) or not name.strip()
                or not isinstance(room,str) or not isinstance(offer['subways'],list)):
            raise SourceError('相寓房源标识、户型或出租方式异常')
        if (kind == 2 and (not re.fullmatch(r'卧室[A-Z]',room) or bedrooms < 2)
                or kind == 1 and room):
            raise SourceError('相寓合租卧室标记与租赁方式冲突')
        if not all(type(n) in (int,float) and isfinite(n) and n > 0 for n in (area,rent)):
            raise SourceError('相寓租金或面积值无效')
        suffix = '-'+room if room else ''
        detail = '/view/'+str(offer['id'])
        card = page.cards[detail].removeprefix('VR')
        title = f'{mode}·{name} {bedrooms}居室{suffix}'
        if (item['url'] != BASE+detail or item['name'] != f'{name}·{bedrooms}居{suffix}'
                or not card.startswith(title+str(area)+'㎡')
                or not card.endswith('¥'+str(rent)+'/月') or offer['rentPriceStr'] != str(rent)):
            raise SourceError('相寓卡片与结构化房源的面积、月租或标题不一致')
        district = DISTRICTS[offer['districtName']]
        lo,hi = scope['priceRange']
        if (area < scope['minArea'] or not lo <= rent/area <= hi or bedrooms < 1
                or bedrooms == 1 and area >= 100 or room and area >= 100
                or build.review_area('相寓', name, area)):
            continue
        located = locate(name,district,offer['subways'])
        if not located or not in_area(name,located[0],district,scope):
            continue
        _,loc = located
        row = dict(source='相寓', name=name, district=district, kind='市场挂牌',
                   url=BASE+detail, listUrl=BASE+path, month=day.isoformat()[:7],
                   date=day.isoformat(), count=1, rent=rent, area=area,
                   bedrooms=bedrooms, halls=halls, price=round(rent/area,4),
                   leaseMode=mode, areaBasis='房间面积' if room else '整套面积',
                   evidence=f'相寓{mode}卡片和同一编号的房源数据一致，{bedrooms}室{halls}厅，'
                            f'{room or "整套"}标注面积{area}㎡，月租{rent}元。',
                   note='按上海采集日记录公开挂牌快照，未披露原发布日期。', **loc)
        if room:
            row['roomArea'] = area
        build.validate(row)
        rows.append(row)
    return len(items), rows


def collect(client, day, start, scope, pages):
    for path in list(PAGES)[:pages]:
        yield parse_page(client.get(BASE+path), day, scope, path)


def read_local(path, day, start, scope):
    when = date.fromisoformat(path.stem)
    if path.suffix != '.html' or path.stem != when.isoformat() or when > day:
        raise ValueError('相寓存档需按实际采集日命名 YYYY-MM-DD.html')
    if when < start:
        return []
    return parse_page(path.read_text(encoding='utf-8-sig'),when,scope)[1]
