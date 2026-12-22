"""Shanghai Rentals. Use the visible RMB / month table and independently check the detail block."""
from datetime import date
from decimal import Decimal
import re
from urllib.parse import urljoin, urlsplit

from scripts import build
from .sources import SourceError

BASE = 'https://www.shanghai-rentals.com'
INDEX = BASE + '/property-list/'
SOURCE = 'Shanghai Rentals'
# Local OSM labels plus exact spellings used by this site.
STATIONS = build.read("station_names.json")
STATIONS.update({'Dong’an Road': '东安路',
 'Jiaotong University': '交通大学',
 'Jing’an Temple': '静安寺',
 'West Yan’an Road': '延安西路',
 'Xintiandi': '一大会址·新天地'})

MONTHS = ('January','February','March','April','May','June','July','August','September','October','November','December')
SHORT = ('Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec')
# Explicit exclusions take priority over whole-apartment category metadata.
PARTIAL = re.compile(
    r'\b(?:flat[- ]?share|co[- ]?living|house[- ]?share|room[- ]?mates?|flatmates?|shared apartment|'
    r'shared (?:flat|house|room|bedroom|bathroom|kitchen|living room)|room for rent|renting (?:a |one )?room|'
    r'per (?:bed|room|person)|private room|single room|share (?:a |an |the )?(?:flat|apartment|room)|'
    r'room (?:only|available|in (?:a |an |the )?(?:flat|apartment))|shared housing|'
    r'(?:flat|apartment) (?:to share|share)|sharing a (?:flat|apartment)|'
    r'sublet(?:ting)? (?:a |one )?(?:room|bedroom)|bedroom for rent|looking for a tenant to share)\b'
    r'|合租|分租|只租一间|床位|找室友|按间|出租单间|隔断出租',re.I)


def document(text):
    from lxml import html
    return html.fromstring(text)


def text_of(node):
    return ' '.join(node.text_content().split())


def one(items):
    return items[0] if len(items)==1 else None


def calendar_day(value, months=MONTHS):
    m = re.fullmatch(r'([A-Za-z]+) (\d{1,2}), (\d{4})',value)
    if not m or m[1] not in months:
        return None
    try:
        return date(int(m[3]), months.index(m[1])+1, int(m[2]))
    except ValueError:
        return None


def verified_site_links(doc, xpath, index, prefix, number, *, numeric=False):
    """Follow only published same-origin detail and pagination links in the listing body."""
    base = 'https://' + urlsplit(index).netloc
    links = []
    for href in doc.xpath(xpath):
        url = urljoin(index,href)
        pattern = r'\d+' if numeric else r'[^/?#]+/'
        if re.fullmatch(re.escape(base+prefix)+pattern,url) and url not in links:
            links.append(url)
    if not links:
        raise SourceError('公开住宅列表无详情链接，请核对访问状态和页面结构')
    next_url = index + (f'?page={number+1}' if numeric else f'page/{number+1}/')
    published = {urljoin(index,h) for h in doc.xpath('//a/@href')}
    return links, next_url if next_url in published else None


def pages_of_offers(client, day, start, pages, index, listing, parse):
    # Keep pages serial. PublicClient checks robots and applies the source crawl delay.
    seen, quotes = set(), set()
    for page in range(1,pages+1):
        links, index = listing(document(client.get(index)),page)
        rows = []
        bad_encoding = 0
        for url in links:
            if url in seen:
                continue
            seen.add(url)
            try:
                page_text = client.get(url)
            except UnicodeDecodeError as exc:
                # One invalid detail was observed on Shanghai Rentals. Never repair a
                # corrupt price by guessing its charset. Repeated failures stop the source.
                bad_encoding += 1
                if bad_encoding > 1:
                    raise SourceError('多个住宅详情字符编码异常，已暂停该来源') from exc
                continue
            row = parse(page_text, url, day, start)
            if row is not None:
                key = (row['name'], row.get('district'), row['area'], row['rent'])
                if key not in quotes:
                    quotes.add(key)
                    rows.append(row)
        yield len(links), rows
        if not index:
            break


def quote(source,url,day,rent,area,position,note,evidence):
    amount, size = int(rent), float(area)
    if not (amount>0 and size>0):
        return None
    row = dict(source=source, url=url, month=day.isoformat()[:7], date=day.isoformat(),
               rent=amount, area=size, price=round(amount/size,4), count=1,
               leaseMode='整租', areaBasis='整套面积', kind='市场挂牌', note=note,
               evidence=evidence, **position)
    build.validate(row)
    return row


def residential_point(pt):
    return dict(name=pt['name'], lng=pt['lng'], lat=pt['lat'], precision='小区',
                locationUrl='https://www.openstreetmap.org/'+pt['osm'])


def locate(details):
    names = []
    stations = []
    for label, value in details:
        if label=='Compound':
            names.extend(re.findall(r'[（(]([\u4e00-\u9fff]{2,})[）)]',value))
        for description in (label, value):
            for part in description.split(';'):
                match=re.match(r'^([^()]+) Station \(Lines? ([\d, ]+)\)',part.strip())
                if match:
                    name = STATIONS.get(match[1])
                    lines = {v.strip() for v in match[2].split(',')}
                    if name and lines <= set(build.STATIONS[name]['lines']):
                        stations.append(build.STATIONS[name])
    station = stations[0] if stations else None
    compound = one(list(dict.fromkeys(names)))
    if compound:
        options = [pt for pt in build.PLACES.get(compound, ())
                   if not station or build.km(station, pt)<=2]
        if len(options)==1:
            return residential_point(options[0])
    if station:
        return dict(name=compound or station['name']+'站附近',station=station['name'])
    return None


def parse_detail(page,url,day,start):
    dom = document(page)
    block = one(dom.xpath('//div[@id="property-detail-wrap"]'))
    if block is None or one(dom.xpath('//link[@rel="canonical"]/@href'))!=url:
        raise SourceError('Shanghai Rentals 详情或原始地址变化')
    desc = one(dom.xpath('//div[@id="property-description-wrap"]'))
    heading = one(dom.xpath('//h1'))
    if desc is None or heading is None or PARTIAL.search(text_of(heading)+' '+text_of(desc)):
        return None
    if re.search(r'\b(?:office use|live/work|retail|shop|commercial space)\b',text_of(heading),re.I):
        return None
    visible = [text_of(el) for el in block.xpath('.//li')]
    if 'Property Status For Rent' not in visible or not any(
            t.startswith('Property Type ') and t.endswith('Residential') for t in visible):
        return None
    updated = one(block.xpath('.//span[@class="small-text text-secondary"]'))
    match = updated is not None and re.fullmatch(
        r'Updated on (.+) at \d{1,2}:\d{2} (?:am|pm)',text_of(updated))
    when = calendar_day(match[1]) if match else None
    if not when or not start<=when<=day:
        return None
    price = one([v for v in visible if v.startswith('Price ')])
    size = one([v for v in visible if v.startswith('Property Size ')])
    money = re.fullmatch(r'Price ¥(\d{1,3}(?:,\d{3})+|\d+)',price or '')
    extent = re.fullmatch(r'Property Size ([\d]+(?:\.\d+)?) m²',size or '')
    if not money or not extent:
        return None
    rent, area = int(money[1].replace(',','')), Decimal(extent[1])
    details = []
    for tr in desc.xpath('.//tr'):
        cells = tr.xpath('./td')
        if len(cells)==2:
            details.append(tuple(text_of(cell) for cell in cells))
    rents = [v for k,v in details if k=='Rent']
    sizes = [v for k,v in details if k=='Size']
    amount = re.fullmatch(r'(\d{1,3}(?:,\d{3})+|\d+) RMB/month(?: \([^0-9()]+\))?',one(rents) or '')
    # Use the separate indoor amount only when it agrees with the main property-size field.
    unit = re.fullmatch(r'(\d+(?:\.\d+)?) sqm(?: indoor \+ \d+(?:\.\d+)? sqm '
                        r'(?:private garden|courtyard \(天井\)))?',one(sizes) or '')
    if not amount or not unit or rent!=int(amount[1].replace(',','')) or area!=Decimal(unit[1]):
        return None
    position = locate(details)
    if not position:
        return None
    return quote(SOURCE,url,when,rent,area,position,'网页更新日的住宅整套挂牌，偏中高端。',
                 '住宅整套出租，正文人民币月租及平方米数与详情栏两项逐一核对。')


def listing(doc,number):
    return verified_site_links(doc,'//div[contains(@class,"listing-view")]//h2/a/@href',
                               INDEX,'/property/',number)


def collect(client,day,start,scope,pages):
    yield from pages_of_offers(client,day,start,pages,INDEX,listing,parse_detail)
