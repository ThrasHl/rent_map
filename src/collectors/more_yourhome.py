"""Verified YourHomeSH whole-home apartment listing, keyed by its public URL."""
from datetime import date
import re

from scripts import build
from .sources import SourceError

BASE = 'https://yourhomesh.com'
URL = BASE+'/properties/3-bedroom-apartment-for-rent-near-zhongshan-park-line-2-3-4/'
SOURCE = 'YourHomeSH'
MONTHS = ('January','February','March','April','May','June','July','August',
          'September','October','November','December')
PRICE = r'¥([1-9]\d{0,2}(?:,\d{3})+)'


def text(node):
    return ' '.join(node.text_content().split())


def parse(raw, day, start, scope):
    from lxml import html
    tree = html.fromstring(raw)

    def one(xpath):
        nodes = tree.xpath(xpath)
        if len(nodes)!=1:
            raise SourceError('YourHomeSH 详情栏目缺失或重复')
        return text(nodes[0])
    def field(name):
        return one('//div[@class="listing_detail col-md-6 '+name+'"]')

    headline = one('//h1[@class="entry-title entry-prop"]')
    updated = one('//ul[@class="overview_element overview_updatd_on"]')
    if not headline.startswith('3 Bedroom Apartment for Rent Near Zhongshan Park'):
        raise SourceError('YourHomeSH 标题或户型发生变化')
    stamp = re.fullmatch(r'Updated On: ([A-Za-z]+) (\d{1,2}), (\d{4})', updated)
    if not stamp or stamp[1] not in MONTHS:
        raise SourceError('YourHomeSH 缺少更新日期')
    when = date(int(stamp[3]),MONTHS.index(stamp[1])+1,int(stamp[2]))
    if when>day:
        raise SourceError('更新日期晚于采集日期')
    if when<start or '长宁区' in scope['exclude']:
        return []
    heading = one('//div[@class="price_area"]')
    price = re.fullmatch(PRICE,heading)
    size = re.fullmatch(r'Property Size: (\d+(?:\.\d+)?) sqm',field('property_size'))
    if (not size or not price or field('property_default_price')!='Price: '+heading
            or field('property_default_property_size')!='Property Size: '+size[1]
            or field('property_default_bedrooms')!='Bedrooms: 3'):
        raise SourceError('YourHomeSH 月租、面积单位或室数冲突')
    desc = one('//div[@class="wpestate_property_description"]')
    details = [text(x) for x in tree.xpath('//div[@class="wpestate_property_description"]/ul/li')]
    if ('Compound: Chuntian Garden (春天花园)' not in details
            or 'Location: Tianshan, Changning District' not in details
            or 'Monthly Rent: '+heading not in details
            or not any(x.startswith('Size: '+size[1]+' sqm | Floor: ') for x in details)
            or size[1]+' sqm 3-bedroom apartment for rent' not in desc
            or any(term in desc for term in ('shared apartment','room for rent','flatshare','per room'))
            or any(quote!=price[1] for quote in re.findall(r'(?:¥|RMB )([\d,]+)',desc))):
        raise SourceError('YourHomeSH 户型说明、项目地点或整套月租冲突')
    name, district = '春天花园', '长宁区'
    locations=[p for p in build.PLACES.get(name,()) if build.district(p['lng'],p['lat'])==district]
    if len(locations)!=1:
        raise SourceError('没有同区唯一同名住宅定位')
    place = locations[0]
    area, rent = float(size[1]), int(price[1].replace(',',''))
    if area<=0 or rent<=0:
        raise SourceError('房屋面积和月租须为正')
    row = dict(name=name, source=SOURCE, url=URL, month=when.isoformat()[:7],
               date=when.isoformat(), kind='市场挂牌', count=1, area=area, bedrooms=3,
               rent=rent, price=round(rent/area,4), district=district,
               lng=place['lng'],lat=place['lat'],precision='小区',
               locationUrl='https://www.openstreetmap.org/'+place['osm'],
               leaseMode='整租',areaBasis='整套面积',
               note='按 YourHomeSH 公开详情更新日归月。按同区唯一同名住宅定位。',
               evidence=f'整套三室公寓，面积栏、户型介绍与明细一致，{area:g} ㎡。月租清单、页首和价格栏均为人民币 {rent} 元。')
    build.validate(row)
    return [row]


def collect(client, day, start, scope, pages):
    if pages > 0:
        yield 1, parse(client.get(URL),day,start,scope)
