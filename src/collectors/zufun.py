"""上海租房网门店页，逐条读取可核验的公寓整租卡片。

collect 仅访问核验过的门店 URL，不进入列表验证页、筛选、排序、预约或联系方式。
read_local 接收 JSON 数组，每项含 url、day（实际保存页面日期）与 html（门店页文本）。
门店明示相对时间的页面只归入当日快照，不根据相对天数推断历史发布日。
"""
from datetime import date
import json
import re

from scripts import build
from .anjuke import REGIONS
from .sources import SourceError

BASE = 'https://sh.zufun.cn'

# Direct public store links from the indexed property pages, without query filters.
STORES = (
    '/property/29374', '/property/29431', '/property/29172', '/property/29313/',
    '/property/29628', '/property/29242/', '/property/30426/', '/property/30428',
    '/property/30434/', '/property/30427', '/property/25056', '/property/25059/',
    '/property/29176/', '/property/29168/', '/property/28876', '/property/29174/',
    '/property/29173/', '/property/29175/', '/property/29159/', '/property/28875/',
    '/property/29177/', '/property/29169',
)


def parse_page(url, source, observed, scope):
    from lxml import html
    if url not in {BASE + path for path in STORES}:
        raise ValueError('需要已核验的门店 URL')
    if not isinstance(source, str) or not source.strip() or '正在验证' in source:
        raise SourceError('门店页未正常加载或访问受限')
    doc = html.fromstring(source)
    names = doc.xpath('//h1[@class="ppt-name"]/text()')
    districts = doc.xpath('//li/span[text()="地址："]/following-sibling::a[1]/text()')
    stops = doc.xpath('//li/span[@class="icon-train"]/following-sibling::text()[1]')
    cards = doc.xpath('//div[@class="f-l apart-list-des"]')
    prices = doc.xpath('//div[@class="apart-list-btns"]')
    if len(names) != 1 or len(districts) != 1 or not cards or len(cards) != len(prices):
        raise SourceError('门店名、行政区、房型或报价结构变化')
    name, district = names[0].strip(), REGIONS.get(districts[0].strip())
    if not name or not district or doc.xpath('//title/text()') != [name + '租房 - 上海租房网']:
        raise SourceError('门店名、城市或行政区不一致')
    if len(stops) != 1 or district in scope['exclude'] or scope['excludeLingang'] and '临港' in name:
        return len(cards), []
    distance = re.fullmatch(r'距(.+)地铁站步行(\d+)分钟', stops[0].strip())
    if not distance or not 0 < int(distance[2]) <= 20:
        return len(cards), []
    station, minutes = distance.groups()
    if station not in build.STATIONS:
        return len(cards), []
    point = build.STATIONS[station]
    if district != build.district(point['lng'], point['lat']):
        # Do not count a station belonging to a different district as the property without evidence.
        return len(cards), []
    if scope['excludeLingang'] and district == '浦东新区' and build.south_of_river(point['lng'], point['lat']):
        return len(cards), []
    rows, seen = [], set()
    low, high = scope['priceRange']
    for card in cards:
        anchors = card.xpath('./a[@class="font-size-large link"]')
        dimensions = card.xpath('./p[not(@class)]/text()')
        buttons = card.xpath('./following-sibling::*[1][self::div and @class="apart-list-btns"]')
        if len(anchors) != 1 or len(dimensions) != 1 or len(buttons) != 1:
            raise SourceError('房型、面积和月租未能在同一卡片中对应')
        title = anchors[0].text_content().strip()
        offer = re.fullmatch(r'F(\d+)\s+整租[一二三四五六七八九]居', title)
        if not offer or '公寓直租' not in card.text_content() or '合租' in card.text_content():
            continue
        code = offer[1]
        if buttons[0].get('data-id') != code or anchors[0].get('href') != 'HTTPS://sh.zufun.cn/apt/' + code:
            raise SourceError('房源编号不一致')
        attr = re.fullmatch(r'([1-9]\d*)室(\d+)厅\d+卫\s*\|\s*(\d+(?:\.\d+)?)平米\s*\|\s*\d+层',
                            dimensions[0].strip())
        price = buttons[0].xpath('./span[@class="c-orange apart-list-price"]')
        if not attr or len(price) != 1 or (price[0].tail or '').strip() != '元/月':
            continue
        beds, halls, area = int(attr[1]), int(attr[2]), float(attr[3])
        amount = price[0].text_content().strip()
        if not re.fullmatch(r'[1-9]\d*', amount):
            continue
        rent = int(amount)
        if (beds > 9 or title[-2] != '零一二三四五六七八九'[beds] or beds == 1 and area >= 100 or
                not area or area < scope['minArea'] or not low <= rent / area <= high):
            continue
        key = (area, rent)
        if key in seen:
            continue
        seen.add(key)
        row = dict(name=name, source='上海租房网', url=url, district=district, station=station,
                   month=observed.isoformat()[:7], date=observed.isoformat(), area=area, rent=rent,
                   price=round(rent / area, 4), count=1, kind='市场挂牌', leaseMode='整租',
                   areaBasis='整套面积', bedrooms=beds, halls=halls,
                   evidence=f'门店直租 F{code} 整租{beds}室{halls}厅，卡片标示{area:g}平米及{rent}元/月。',
                   note=f'按实际访问当日挂牌快照归月，距{station}站步行{minutes}分钟。未使用门店起价。')
        build.validate(row)
        rows.append(row)
    return len(cards), rows


def collect(client, day, start, scope, pages):
    if start > day:
        raise ValueError('采集日期早于起始日')
    for path in STORES[:pages]:
        url = BASE + path
        yield parse_page(url, client.get(url), day, scope)


def read_local(path, day, start, scope):
    records = json.loads(path.read_text(encoding='utf-8-sig'))
    result = []
    for item in records:
        observed = date.fromisoformat(item['day'])
        if start <= observed <= day:
            _, rows = parse_page(item['url'], item['html'], observed, scope)
            result.extend(rows)
    return result
