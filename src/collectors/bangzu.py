"""帮租房上海公开检索摘录，直接访问跳转时只处理本地已取得的公开资料。

read_local(path, day, start, scope) 接收 UTF-8 .txt。保留每条来源链接、
页首报价行、溯源编号和更新时间行、房源信息数值及小区名，不需要个人资料。
多条用 80 个减号分隔。仅收录明示为整租的整套住宅或公寓。
"""
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import re

from scripts import build
from .anjuke import REGIONS

BASE = 'https://www.jxbzfkj.com'
# An independent listing at the same street number explicitly mentions the Line 5 station.
VERIFIED = {
    ('寓见573公寓', '闵行区', '上海闵行区光华路573号'):
        ('颛桥', 'https://sh.zu.anjuke.com/fangyuan/minhang-q-zhuanqiao/x1-px3-lx6-v1/'),
}
ZONE = timezone(timedelta(hours=8))


def parse(section, day, start, scope):
    urls = set(re.findall(r'https://(?:www\.)?jxbzfkj\.com/(?:zufang|cat)/\d+\.html', section))
    if len(urls) != 1 or re.search(r'合租|分租|单间|次卧|床位|主卧出租|隔断|短租|办公室|日租', section):
        return
    location = re.search(r'溯源编号：(SH01-[A-Z0-9-]+) 更新时间：(\d{10}) 浏览次数：\d+ 位置：上海 · (\S+) · ([^\n]+)', section)
    if not location:
        return
    observed = datetime.fromtimestamp(int(location[2]), ZONE).date()
    if not start <= observed <= day:
        return
    district = REGIONS.get(location[3])
    name = location[4].strip()
    if (not district or district in scope['exclude'] or
            re.search(r'\d+(号|弄|单元|室|栋|楼|层)', name) or
            '\nlocation_on ' + name + '\n' not in section):
        return
    summary = re.search(r'¥(\d+) 元/月\s+(公寓|房屋出租) 整租 ([1-9]\d*)室(\d+)厅(?:\d+卫)? ([\d.]+)㎡ (\S+)', section)
    if not summary or summary[6] != location[3]:
        return
    details = section.split('## 房源信息')
    if len(details) != 2:
        return
    detail = re.search(r'户型\s+([1-9]\d*)室(\d+)厅(?:\d+卫)?\s+面积\s+([\d.]+) ㎡\s+租赁方式\s+整租\s+租金\s+¥(\d+) 元/月\s+租金单价\s+([\d.]+) 元/㎡/月', details[1])
    if not detail or not re.search(r'房源类型\s+(住宅|公寓)\s+所在区域\s+上海 · ' + re.escape(location[3]) + r'\s', details[1]):
        return
    beds, halls, area, rent = int(detail[1]), int(detail[2]), Decimal(detail[3]), int(detail[4])
    if (beds, halls, area, rent) != (int(summary[3]), int(summary[4]), Decimal(summary[5]), int(summary[1])):
        return
    if not area or area < scope['minArea'] or (beds == 1 and area >= 100):
        return
    low, high = scope['priceRange']
    if not low <= rent / area <= high or abs(Decimal(detail[5]) - rent / area) > Decimal('0.5'):
        return
    points = [p for p in build.PLACES.get(name, ()) if build.district(p['lng'], p['lat']) == district]
    if len(points) == 1:
        point, = points
        geo = dict(lng=point['lng'], lat=point['lat'], locationUrl='https://www.openstreetmap.org/' + point['osm'])
        note = '按同区唯一同名小区定位。'
    else:
        address = re.search(r'地　　址：(上海\S+号)\s', details[1])
        if not address or (name, district, address[1]) not in VERIFIED:
            return
        station, link = VERIFIED[(name, district, address[1])]
        point = build.STATIONS[station]
        if build.district(point['lng'], point['lat']) != district:
            return
        geo = dict(station=station, locationUrl=link)
        note = f'同一门牌的公开整租列表关联{station}站，按站点近似定位。'
    if scope['excludeLingang'] and ('临港' in name or
            district == '浦东新区' and build.south_of_river(point['lng'], point['lat'])):
        return
    row = dict(name=name, source='帮租房', url=urls.pop(), district=district, kind='市场挂牌',
               month=observed.isoformat()[:7], date=observed.isoformat(), area=float(area), rent=rent,
               price=round(rent / float(area), 4), count=1, leaseMode='整租', areaBasis='整套面积',
               evidence=f'溯源编号 {location[1]}。整租，房型、面积、月租均与页首一致，已复算单位月租。',
               bedrooms=beds, halls=halls, note='公开索引，按原文更新时间归月，使用折扣前挂牌月租。' + note,
               **geo)
    build.validate(row)
    return row


def read_local(path, day, start, scope):
    if path.suffix != '.txt':
        raise ValueError('需要帮租房 .txt 公开索引')
    text = path.read_text(encoding='utf-8-sig')
    if '溯源编号：' not in text or '## 房源信息' not in text:
        raise ValueError('缺少必要的帮租房核验信息')
    rows = []
    seen = set()
    for section in text.split('-' * 80):
        row = parse(section, day, start, scope)
        if row:
            key = tuple(row[k] for k in ('district', 'name', 'month', 'area', 'rent'))
            if key not in seen:
                seen.add(key)
                rows.append(row)
    return rows
