"""安居客公开索引摘录。未取得稳定公开房源页时不请求详情。

read_local 支持 UTF-8 .txt（完整的索引文本，以 80 个减号分隔，包含房屋信息）
或 .json（extract_index 返回的核验字段数组）。summary 是页首月租、室厅、面积。
整租列表摘录为 {"checked": "YYYY-MM-DD", "listings": [...]}，单项保留
url、age、checked、name、region、bedrooms、halls、floor、area、rent、leaseMode。
也可提供 {"checked": "YYYY-MM-DD", "pages": [...]}，pages 为原始索引页文本数组。
只采列表整租描述明确、小区在区内唯一、原始标题无合租及面积冲突的完整卡片。
field 必须保留原文的「面积」或「合租面积」，part 为原文的合租户型。
此适配器不从通用面积字段或其他房源推断某间卧室的面积。
"""
from collections import defaultdict
from datetime import date, timedelta
import json
import math
import re

from scripts import build

BASE = 'https://sh.zu.anjuke.com'
REGIONS = {'浦东': '浦东新区', '黄浦': '黄浦区', '徐汇': '徐汇区', '静安': '静安区',
           '长宁': '长宁区', '杨浦': '杨浦区', '虹口': '虹口区', '闵行': '闵行区',
           '普陀': '普陀区', '宝山': '宝山区', '嘉定': '嘉定区', '松江': '松江区',
           '奉贤': '奉贤区', '崇明': '崇明区', '青浦': '青浦区', '金山': '金山区'}


def extract_index(text):
    """只保存双重核对所需字段，去除描述、联系人和地址。"""
    for section in text.split('-' * 80):
        url = re.search(r'\((https://sh\.zu\.anjuke\.com/fangyuan/\d+)\)', section)
        parts = section.split('## 房屋信息')
        if not url or len(parts) != 2:
            continue
        detail = parts[1].split('## 房屋配套')[0]
        header = re.search(r'(\d+)元/月\s+(\d+室\d+厅)\s+([\d.]+)平方米\s+\* (整租|合租)', parts[0])
        source = re.search(r'房屋编码：(\d+)，更新时间：(\d+)年(\d+)月(\d+)日', detail)
        rent = re.search(r'\* (\d+)元/月', detail)
        layout = re.search(r'\* 户型： (\d+室\d+厅\d+卫)', detail)
        part = re.search(r'\* 合租户型： (\d+室\d+厅\d+卫)', detail)
        area = re.search(r'\* (面积|合租面积)： ([\d.]+)平方米', detail)
        name = re.search(r'\* 小区： ([^\n]+?)\s+\(([^ ]+) [^)]*\)', detail)
        kind = re.search(r'\* 类型： (\S+)', detail)
        if not all((header, source, rent, layout, area, name, kind)):
            continue
        if re.search(r'未核验|床位|隔断|日租|非住宅|地下室|月起|起租价', section):
            continue
        if header[4] == '整租' and re.search(
            r'合租|分租|单间|主卧出租|次卧出租|房间出租|出租一间|独立一间|一间出租|只租一间|次卧招',
            section,
        ):
            continue
        if header[4] == '合租' and re.search(r'整租|整套出租|独栋别墅', section):
            continue
        if any(p != rent[1] for p in re.findall(r'(\d+)元/月', section)):
            continue
        if name[1] + '，' not in section.strip().splitlines()[0]:
            continue
        yield dict(url=url[1], name=name[1], region=name[2],
                   date=date(int(source[2]), int(source[3]), int(source[4])).isoformat(),
                   code=source[1], kind=kind[1], leaseMode=header[4],
                   summary=[int(header[1]), header[2], float(header[3])],
                   rent=int(rent[1]), layout=layout[1], part=part[1] if part else '',
                   field=area[1], area=float(area[2]))


def offer(raw, day, start, scope):
    """一条摘录的房屋编码、更新时间、房型、租金、面积和定位必须同时可核。"""
    if not re.fullmatch(r'[0-9]+', raw['code']) or raw['url'] != BASE + '/fangyuan/' + raw['code']:
        return
    observed = date.fromisoformat(raw['date'])
    if not start <= observed <= day or raw['kind'] not in ('普通住宅', '公寓'):
        return
    layout = re.fullmatch(r'([1-9]\d*)室(\d+)厅\d+卫', raw['layout'])
    if not layout:
        return
    beds, halls = map(int, layout.groups())
    area, rent = raw['area'], raw['rent']
    if not all(type(n) in (int, float) and math.isfinite(n) and n > 0 for n in (area, rent)):
        return
    if raw['summary'] != [rent, f'{beds}室{halls}厅', area]:
        return
    low, high = scope['priceRange']
    if area < scope['minArea'] or not low <= rent / area <= high:
        return
    name = raw['name']
    district = REGIONS.get(raw['region'])
    if not district or district in scope['exclude']:
        return
    points = [p for p in build.PLACES.get(name, ()) if build.district(p['lng'], p['lat']) == district]
    if len(points) != 1:
        return
    point, = points
    if scope['excludeLingang'] and ('临港' in name or
            district == '浦东新区' and build.south_of_river(point['lng'], point['lat'])):
        return
    if raw['leaseMode'] == '合租':
        if (raw['field'] != '合租面积' or beds < 2 or
                not re.fullmatch(r'1室\d+厅\d+卫', raw['part'])):
            return
        if 'totalArea' in raw and (type(raw['totalArea']) not in (int, float) or
                                   not math.isfinite(raw['totalArea']) or area >= raw['totalArea']):
            return
        basis = dict(areaBasis='房间面积', roomArea=area)
        evidence = f"房屋信息列明户型{raw['layout']}，合租户型{raw['part']}，合租面积{area:g}㎡。"
    elif raw['leaseMode'] == '整租':
        if raw['field'] != '面积' or raw['part'] or 'roomArea' in raw or beds == 1 and area >= 100:
            return
        basis = dict(areaBasis='整套面积')
        evidence = f"整租标记，户型{raw['layout']}，房屋信息与页首面积和月租一致。"
    else:
        return
    if build.review_area('安居客', name, area):
        return
    row = dict(name=name, source='安居客', url=raw['url'], district=district, kind='市场挂牌',
               month=raw['date'][:7], date=raw['date'], leaseMode=raw['leaseMode'], count=1,
               evidence=evidence, bedrooms=beds, halls=halls, area=area, rent=rent,
               note='公开索引摘录，房屋编码与链接一致，按更新日归月。',
               price=round(rent / area, 4), lng=point['lng'], lat=point['lat'], precision='小区',
               locationUrl='https://www.openstreetmap.org/' + point['osm'], **basis)
    build.validate(row)
    return row


def convert(records, day, start, scope):
    offers = []
    quotes = defaultdict(set)
    layouts = defaultdict(set)
    for item in records:
        row = offer(item, day, start, scope)
        if not row:
            continue
        quotes[row['url'], row['date']].add((row['name'], row['area'], row['rent'], row['leaseMode']))
        if row['leaseMode'] == '整租':
            layouts[row['name'], row['date'], row['area'], row['bedrooms'], row['halls']].add(row['rent'])
        offers.append(row)
    seen = set()
    for row in sorted(offers, key=lambda r: (r['date'], r['url']), reverse=True):
        if len(quotes[row['url'], row['date']]) != 1:
            continue
        if (row['leaseMode'] == '整租' and
                len(layouts[row['name'], row['date'], row['area'], row['bedrooms'], row['halls']]) > 1):
            continue
        key = tuple(row[k] for k in ('district', 'name', 'month', 'area', 'rent', 'leaseMode'))
        if key not in seen:
            seen.add(key)
            yield row


def extract_cards(text, checked):
    """Read whole-unit list cards only. Keep neither descriptive copy nor contact data."""
    for section in text.split('-' * 80):
        url = re.search(r'\((https://sh\.zu\.anjuke\.com/fangyuan/[-a-z0-9/]+/)\)', section)
        age = re.search(r'Crawled: (yesterday|[2-5] days ago|last week);', section)
        if not url or not age:
            continue
        for card in section.split('\n### ')[1:]:
            lines = [line.strip() for line in card.splitlines() if line.strip()]
            if not 5 <= len(lines) <= 12:
                continue
            if re.search(
                r'未核验|床位|隔断|日租|非住宅|地下室|月起|起租价|合租|分租|单间|主卧|次卧|独卫| room|'
                r'单卧|房间出租|出租一间|独立一间|一间出租|只租一间|次卧招|办公室|写字楼|商铺|办公|整层|'
                r'商场|按天|优惠价|活动价|单人间|短租|酒店式|多人间|男生|女生|地下|隔间|单租|户合住|独立厨卫',
                card,
            ):
                continue
            unit = re.fullmatch(r'([1-9]\d*)室(\d+)厅\|([\d.]+)平米\|([^|]+)', lines[1])
            location = re.match(r'^(\S+)\s+(\S+?)-([^ ]+) ', lines[2])
            if not unit or not location or location[2] not in REGIONS or not lines[3].startswith('整租 '):
                continue
            prices = [line for line in lines if re.fullmatch(r'\d+ 元/月', line)]
            if len(prices) != 1 or len(re.findall(r'\d+\s*元/月', card)) != 1:
                continue
            title = re.search(r'([1-9]\d*)室(\d+)厅', lines[0])
            if title and title.groups() != (unit[1], unit[2]):
                continue
            yield dict(url=url[1], age=age[1], checked=checked.isoformat(), name=location[1], region=location[2],
                       bedrooms=int(unit[1]), halls=int(unit[2]), area=float(unit[3]), floor=unit[4],
                       rent=int(prices[0].split(' ')[0]), leaseMode='整租')


def snapshot(item, checked, day, start, scope):
    """Only use audited whole-home cards marked as visible within one known month."""
    if item['checked'] != checked.isoformat() or checked > day:
        raise ValueError('请核对检索日期')
    if item['age'] not in ('last week', 'yesterday', '2 days ago', '3 days ago', '4 days ago', '5 days ago'):
        return
    # Keep a conservative observation window. Do not pretend that a search index
    # exposes an exact listing day or use a relative date near a month boundary.
    left, right = checked.replace(day=1), checked - timedelta(days=1)
    if checked.day < 16 or left < start:
        return
    if not re.fullmatch(r'https://sh\.zu\.anjuke\.com/fangyuan/[-a-z0-9/]+/', item['url']):
        return
    if item['leaseMode'] != '整租' or 'roomArea' in item or 'part' in item:
        return
    beds, halls, area, rent = (item[k] for k in ('bedrooms', 'halls', 'area', 'rent'))
    if type(beds) != int or type(halls) != int or beds < 1 or halls < 0:
        return
    if not all(type(n) in (int, float) and math.isfinite(n) and n > 0 for n in (area, rent)):
        return
    low, high = scope['priceRange']
    if area < scope['minArea'] * beds or not low <= rent / area <= high or beds == 1 and area >= 100:
        return
    name = item['name']
    if build.review_area('安居客', name, area):
        return
    district = REGIONS.get(item['region'])
    if not district or district in scope['exclude']:
        return
    points = [p for p in build.PLACES.get(name, ()) if build.district(p['lng'], p['lat']) == district]
    if len(points) != 1:
        return
    point, = points
    if scope['excludeLingang'] and ('临港' in name or
            district == '浦东新区' and build.south_of_river(point['lng'], point['lat'])):
        return
    row = dict(name=name, source='安居客', url=item['url'], district=district, kind='市场挂牌',
               month=checked.isoformat()[:7], observedWithin=[left.isoformat(), right.isoformat()],
               leaseMode='整租', areaBasis='整套面积', count=1, bedrooms=beds, halls=halls,
               area=area, rent=rent, price=round(rent / area, 4),
               evidence=f'列表同一张整租卡片载明{beds}室{halls}厅、{area:g}平米及{rent}元/月。',
               note=f"{checked.isoformat()} 检索时索引标注 {item['age']}，仅确认本月可见，不推断发布日。",
               lng=point['lng'], lat=point['lat'], precision='小区',
               locationUrl='https://www.openstreetmap.org/' + point['osm'])
    build.validate(row)
    return row


def indexed(items, checked, day, start, scope):
    quotes = defaultdict(set)
    offers = []
    for item in items:
        row = snapshot(item, checked, day, start, scope)
        if not row:
            continue
        key = (row['district'],row['name'],row['area'],row['bedrooms'],row['halls'],item['floor'])
        quotes[key].add(row['rent'])
        offers.append((row,key))
    seen = set()
    for row, key in offers:
        if len(quotes[key]) > 1:
            continue
        identity = (row['district'], row['name'], row['area'], row['rent'])
        if identity not in seen:
            seen.add(identity)
            yield row


def read_local(path, day, start, scope):
    text = path.read_text(encoding='utf-8-sig')
    if path.suffix == '.txt':
        records = list(extract_index(text))
    elif path.suffix == '.json':
        records = json.loads(text)
        if isinstance(records, dict):
            checked = date.fromisoformat(records['checked'])
            if 'pages' in records:
                cards = [item for text in records['pages'] for item in extract_cards(text, checked)]
            else:
                cards = records['listings']
            if not isinstance(cards, list) or not cards:
                raise ValueError('无完整的安居客整租列表卡片')
            return list(indexed(cards, checked, day, start, scope))
    else:
        raise ValueError('安居客需要 .txt 索引或 .json 核验摘录')
    if not isinstance(records, list) or not records:
        raise ValueError('缺少安居客核验摘录，或索引摘要结构变化')
    return list(convert(records, day, start, scope))
