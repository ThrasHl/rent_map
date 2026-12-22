"""Taiwu Shanghai listings. Collect verified whole-unit cards only.

Each offer must agree across the visible card, JSON-LD and page data. Extract
no contact details. A station fallback requires the original distance in metres.
"""
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
import json
import math
import re
from urllib.parse import urljoin

from scripts import build
from .sources import SourceError

BASE = 'https://www.taiwu.com'
LIST = BASE+'/zufang/'
SOURCE = '太平洋房屋'
SHANGHAI = timezone(timedelta(hours=8))
# Regional routes verified against the public site map and archived list menus.
# Pagination uses the same published pg suffix as scripts/taiwu_more.py.
ROUTES = (
    ('浦东新区', 'a11'), ('闵行区', 'a8'), ('长宁区', 'a3'), ('徐汇区', 'a2'),
    ('宝山区', 'a9'), ('普陀区', 'a5'), ('黄浦区', 'a1'), ('虹口区', 'a6'),
    ('杨浦区', 'a7'), ('静安区', 'a4'), ('松江区', 'a13'), ('青浦区', 'a14'),
    ('嘉定区', 'a10'),
)
REGIONS = {'浦东' if d == '浦东新区' else d[:-1]:d for d, _ in ROUTES}
REJECT = (
    '合租','分租','群租','只租一间','单间','次卧出租','主卧出租','独立房间','床位','隔断',
    '出租一间','独用一间','只出租一间','出租次卧','出租主卧','房间出租','出租单间','商铺','车位','办公室','商用','办公楼','写字楼','厂房','车库',
    '办公招待','商务中心','大酒店','软件园','商务大厦','企业中心','产业园',
)
# Same manual review exclusions as the previous offline import.
REVIEW_LINKS = {LIST+'TWZ2026121200649-1.html', LIST+'TWZ2026120800231-1.html'}
LAYOUT = re.compile(r'(\d+)室(\d+)厅(\d+)卫')


def clean(text):
    return ' '.join(text.split())


class Cards(HTMLParser):
    """Collect script data and text from an anchor's third ancestor card."""
    VOID = frozenset('area base br col embed hr img input link meta param source track wbr'.split())

    def __init__(self, url):
        super().__init__()
        self.url = url
        self.stack = []
        self.text = []
        self.anchors = {}
        self.states = []
        self.structured = []

    def handle_starttag(self, tag, attrs):
        if tag not in self.VOID:
            self.stack.append((tag, dict(attrs), len(self.text), []))

    def handle_endtag(self, tag):
        if tag in self.VOID:
            return
        for i in range(len(self.stack)-1, -1, -1):
            if self.stack[i][0] == tag:
                break
        else:
            return
        _, attrs, start, anchors = self.stack[i]
        del self.stack[i:]
        if tag == 'script':
            data = ''.join(self.text[start:])
            if data.startswith('window.__INITIAL_STATE__='):
                self.states.append(data.partition('=')[2])
            if attrs.get('type') == 'application/ld+json':
                self.structured.append(data)
            del self.text[start:]
        elif tag == 'a' and 'title' in attrs and attrs.get('href') and len(self.stack) >= 3:
            link = urljoin(self.url, attrs['href'])
            if link.startswith(LIST):
                self.stack[-3][3].append((link, clean(''.join(self.text[start:]))))
        if anchors:
            card = clean(''.join(self.text[start:]))
            for link, title in anchors:
                self.anchors[link] = title, card

    def handle_data(self, data):
        self.text.append(data)


def positive(value):
    return type(value) in (float, int) and math.isfinite(value) and value > 0


def extract(url, content):
    """Return only matched listing facts, never HTML or private agent fields."""
    tree = Cards(url)
    tree.feed(content)
    tree.close()
    if len(tree.states) != 1 or not tree.structured:
        raise SourceError('太平洋房屋缺少列表或返回验证页面')
    data = json.JSONDecoder().raw_decode(tree.states[0])[0]['house']['houseData']
    structured = json.loads(tree.structured[0])
    raw = data['pageList']
    if (structured['@type'] != 'ItemList' or not isinstance(raw, list) or not raw
            or len(raw) != len(structured['itemListElement'])):
        raise SourceError('太平洋房屋结构化报价数量或列表结构变化')
    facts = []
    for item, offer in zip(raw, structured['itemListElement'], strict=True):
        url_detail = offer['url']
        if url_detail != LIST+item['propertyEffectiveNo']+'.html' or url_detail not in tree.anchors:
            continue
        title, card = tree.anchors[url_detail]
        area, rent = item['propertySquare'], item['rentPrice']
        if (not title.startswith('整租 |') or type(item['leaseType']) is not int
                or item['leaseType'] != 1 or not positive(area)
                or not positive(rent) or not item['publishDate'] or not item['estateName']
                or item['estateName'] not in title or offer['offers']['priceCurrency'] != 'CNY'
                or float(offer['offers']['price']) != rent or f'| {area:g}m² |' not in card
                or f' {rent:g} 元/月' not in card):
            continue
        descriptions = [card, *(str(item[k]) for k in (
            'publicTitle', 'propertyDescribe', 'ownerRecommends', 'coreSell'))]
        if any(term in text for term in REJECT for text in descriptions):
            continue
        facts.append(dict(title=title, listing=url_detail, area=area, rent=rent,
                          publishDate=item['publishDate'], region=item['areaName'],
                          estate=item['estateName'], leaseType=item['leaseType'],
                          station=item['nearMetroStationName'], meters=item['nearMetroStationDistance'],
                          layout=[item[k] for k in ('roomNum', 'hallNum', 'toiletNum')], warning=False))
    if not facts:
        raise SourceError('太平洋房屋整页无可交叉核对的整租报价，暂停采集')
    return dict(url=url, page=data['pageNum'], maxPage=data['totalPage'], count=len(raw), rows=facts)


def locate(name, district, station_name, meters):
    def local(p):
        return build.district(p['lng'], p['lat']) == district
    station = build.STATIONS.get(station_name)
    distance = (type(meters) in (int, float) and math.isfinite(meters) and meters >= 0)
    points = [p for p in build.PLACES.get(name, ()) if local(p)]
    near = dict(nearStation=station_name, meters=meters) if station and distance else {}
    if len(points) == 1 and (not station or build.km(points[0], station) <= 2.5):
        point = points[0]
        return point, dict(lng=point['lng'], lat=point['lat'], precision='小区',
                           locationUrl='https://www.openstreetmap.org/'+point['osm'], **near)
    if station and distance and meters <= 1500 and local(station):
        return station, dict(station=station_name, precision='站点', **near)
    return None, {}


def convert(page, day, start, scope):
    """Apply the same housing, scope, date and area checks to live and archived cards."""
    for record in page['rows']:
        district = REGIONS.get(record['region'])
        name, link, title = record['estate'], record['listing'], record['title']
        area, rent = record['area'], record['rent']
        if (not district or district in scope['exclude'] or not name or not link.startswith(LIST)
                or link in REVIEW_LINKS or not title.startswith('整租 |')
                or type(record['leaseType']) is not int or record['leaseType'] != 1
                or name not in title or record['warning'] is not False or any(term in title for term in REJECT)
                or not positive(area) or not positive(rent) or not positive(record['publishDate'])):
            continue
        published = datetime.fromtimestamp(record['publishDate']/1000, SHANGHAI).date()
        if not start <= published <= day:
            continue
        layout = record['layout']
        visible = LAYOUT.search(title)
        if (not isinstance(layout,list) or len(layout) != 3
                or not all(type(x) is int and x >= 0 for x in layout)
                or (visible and list(map(int, visible.groups())) != layout)):
            continue
        bedrooms, halls, baths = layout
        unit = rent/area
        if (area < scope['minArea'] or not scope['priceRange'][0] <= unit <= scope['priceRange'][1]
                or not bedrooms or baths > bedrooms+1 or (area >= 100 and (unit < 45 or bedrooms == 1))
                or build.review_area('太平洋房屋', name, area)):
            continue
        point, geo = locate(name, district, record['station'], record['meters'])
        if not point:
            continue
        if scope['excludeLingang'] and ('临港' in name or
                (district == '浦东新区' and build.south_of_river(point['lng'],point['lat']))):
            continue
        date = published.isoformat()
        loc = (f"网页标注距{record['station']}站 {record['meters']:g} 米，按站点定位。"
               if 'station' in geo else '按同区唯一同名住宅定位。')
        row = dict(name=name, district=district, source=SOURCE, date=date, month=date[:7],
                   url=link, listUrl=page['url'], kind='市场挂牌', leaseMode='整租', areaBasis='整套面积',
                   rent=rent, area=area, count=1, price=round(unit, 4),
                   bedrooms=bedrooms, halls=halls, bathrooms=baths,
                   note='太平洋房屋挂牌，按上海时间的发布日归月。挂牌期间可改价。'+loc,
                   evidence=f'整租标题及出租方式一致，{bedrooms}室{halls}厅{baths}卫，卡片与网页数据均为'
                            f'{area:g} ㎡、{rent:g} 元/月，人民币结构化报价一致。', **geo)
        build.validate(row)
        yield row


def collect(client, day, start, scope, pages):
    """Round-robin city and district pages with one total page budget."""
    entries = [('', '')] + [(name, code) for name, code in ROUTES if name not in scope['exclude']]
    page_no, fetched, seen = 1, 0, set()
    while entries and fetched < pages:
        next_entries = []
        for district, route in entries:
            url = LIST+route+(f'pg{page_no}' if page_no>1 else '')
            parsed = extract(url, client.get(url))
            if parsed['page'] != page_no or parsed['maxPage'] < page_no:
                raise SourceError('太平洋房屋页码与请求不一致')
            if district and any(r['region'] and REGIONS.get(r['region']) != district
                                for r in parsed['rows']):
                raise SourceError('太平洋房屋分区列表与原行政区不一致')
            rows = []
            for row in convert(parsed, day, start, scope):
                key = tuple(row[k] for k in ('district','name','date','area','rent'))
                if row['url'] not in seen and key not in seen:
                    rows.append(row)
                    seen.update((row['url'],key))
            yield parsed['count'], rows
            fetched += 1
            if fetched >= pages:
                return
            if page_no < parsed['maxPage']:
                next_entries.append((district,route))
        entries = next_entries
        page_no += 1


def read_local(path, day, start, scope):
    """Replay line-delimited page facts previously produced by extract()."""
    with path.open('r', encoding='utf-8-sig') as stream:
        for number, line in enumerate(stream, 1):
            page = json.loads(line)
            index = page['page']
            if (type(index) is not int or index < 1 or index > page['maxPage']
                    or not isinstance(page['rows'], list) or not 0 < len(page['rows']) <= page['count']):
                raise SourceError(f'太平洋房屋第 {number} 行页码或卡片数量无效')
            suffix = f'pg{index}' if index > 1 else ''
            urls = {LIST+code+suffix: district for district, code in ROUTES}
            urls[LIST+suffix] = ''
            if page['url'] not in urls:
                raise SourceError(f'太平洋房屋第 {number} 行非已核对的来源列表')
            district = urls[page['url']]
            if district and any(r['region'] and REGIONS.get(r['region']) != district
                                for r in page['rows']):
                raise SourceError(f'太平洋房屋第 {number} 行分区列表与原行政区不一致')
            yield from convert(page, day, start, scope)
