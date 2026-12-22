"""Shanghai Municipal Housing Administration. Reported unit price, operator cutoff date.

read_local accepts the UTF-8 gov_bulletins.json array, containing url, published,
as_of by operator, and prices in RMB per square meter per month."""
from datetime import date, timedelta
from hashlib import sha256
from html.parser import HTMLParser
import json
import re
from urllib.parse import urljoin

from scripts import build
from .sources import SourceError

BASE = 'https://fgj.sh.gov.cn'
INDEX = BASE + '/ggzlzfgsgg/'
SOURCE = '上海市房屋管理局'
TITLE = re.compile(r'市筹公共租赁住房（公积金房源）信息（(\d{4})年(\d+)月）')
HEADER = '平均租金(元/月·M2)'
OPERATORS = {
    '上海地产住房发展有限公司': '地产',
    '上海地矿物业管理有限公司': '地矿',
    '上海市杨浦区公共租赁住房运营管理有限公司': '杨浦',
    '上海杨浦保障性住房有限公司': '杨浦',
    '上海市闵行公共租赁住房投资运营有限公司': '闵行',
    '上海闵行保障性住房有限公司': '闵行',
}
# Match report headings to the operator, district and location checks.
# Read the street address from each retrieved monthly report, never ship it as a table.
# Check page identity before accepting a reported rent when project names repeat.
PROJECTS = {'馨宁公寓': ('4bb73520d05ee4fc19177389a5278b97a0416858b568db8ba116b4ecca91214b', '地产', '徐汇区', 'way/548720178', '馨宁公寓'),
 '昱龙家园(南区)': ('b82781e633f9673fffd30028b508b51e2ab64572faf101f55baf11af7bd9e13d', '地矿', '浦东新区', 'way/1494495236', '秀康新城昱龙家园南区'),
 '体育花苑': ('accbb047002dc8c562662ec67ea86133ad880fd7c30ae356e1fa04a1d0034e98', '地矿', '徐汇区', 'way/1431438102', '体育花苑'),
 '驰骋苑': ('883ac0140556e3e0e7816bf9a9d4d4cd31d7f9d238df04229dfd3c8eba66b320', '地矿', '静安区', 'way/1430538563', '驰骋新苑'),
 '宜川三村小区': ('945cb4a6a3bd40dd5d09ade582004df25741b7360d50dcb4965966e4af878e04', '地矿', '普陀区', 'way/52205757', '宜川三村'),
 '曹杨九村金杨园': ('45f58808529a5b8fe065298361de60b30147c01e9df2787e4054cdf39f786b74', '地矿', '普陀区', 'way/413985679', '金杨园'),
 '真建一小区': ('c8b6ce8c2ca72907dd835924652eae6eba79c3c801773ea2fa01a7695a7071be', '地矿', '普陀区', 'way/1431067072', '真建一小区'),
 '新江湾尚景园': ('ae167cad47f923e9011614d519adf291bf0c3fe62f7b0bc980d58412fa14ef8a', '杨浦', '杨浦区', 'way/610225496', '新江湾尚景园'),
 '上海晶城晶华坊': ('78807da86888b2159c6db37ab57fd115ad4f1b3af122e20f8359e9a710931cbf', '闵行', '闵行区', 'way/367755615', '晶华坊'),
 '君莲慧馨苑': ('47bdcf4e8c36236cd408ee7be89826d9173bec402e544d3e38712fd5d7b4f9a1', '闵行', '闵行区', 'way/1493914399', '君莲慧馨苑'),
 '桃园新城中城苑': ('eca4524f668e35a1f64f5a1113d93dc15e617b7d81425d10a39adec3f261a886', '地矿', '浦东新区', 'way/309175016', '桃园新城中城苑'),
 '桃园新城欧风家园（南区）': ('0fce901221efb84751797f3ef6553e066b4eb07e4d8a6ac445b98fb2e4e21e2b', '地矿', '浦东新区', 'way/1272501586', '欧风家园'),
 '安阁苑(中区)': ('f6afe4176eb0c7bd79080755dc9981d70fc407e969d25e77a085987b7ea49d53', '地矿', '浦东新区', '沈梅路', 'https://sh.5i5j.com/zufang/372793/a5/'),
 '桃园新城安阁苑（北区）': ('7a862127357604540919f6902090cee9b1472293ca14d152f7e8dfe117bda244', '地矿', '浦东新区', '沈梅路', 'https://sh.5i5j.com/zufang/372796/'),
 '中虹佳园': ('0095d0bf6d53f6db7515df8012cc8c6db6cfe75aac5bf45de1082da23a258585',
          '地矿',
          '浦东新区',
          '沈梅路',
          'https://m.99hdf.com/ershoufang/bj-7281758722429288739.html')}


def location(district, osm_or_station, reference):
    if not osm_or_station.startswith('way/'):
        if osm_or_station not in build.STATIONS:
            raise SourceError('公示交通定位发生变化')
        return dict(station=osm_or_station, locationUrl=reference)
    matches = [p for p in build.PLACES.get(reference, ()) if p['osm'] == osm_or_station]
    if len(matches) != 1 or build.district(matches[0]['lng'],matches[0]['lat']) != district:
        raise SourceError('公示项目地理位置发生变化')
    p = matches[0]
    return dict(lng=p['lng'], lat=p['lat'], precision='小区',
                locationUrl='https://www.openstreetmap.org/' + osm_or_station)


class Monthly(HTMLParser):
    def __init__(self, source):
        super().__init__()
        self.links, self.table, self.text = [], [], []
        self.cell = self.field = None
        self.published = self.title = ''
        self.feed(source)
        self.close()

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == 'a' and 'href' in a and TITLE.fullmatch(a.get('title','')):
            self.links.append((a['title'],urljoin(INDEX, a['href'])))
        if tag == 'tr':
            self.table.append([])
        if tag in ('td','th'):
            self.cell = ''
            self.span = int(a.get('colspan',1))
            if not self.table or not 1 <= self.span <= 64:
                raise SourceError('市筹公租房表格结构变化')
        if tag == 'h2' and a.get('id') == 'ivs_title':
            self.field = 'title'
        if tag == 'small' and a.get('id') == 'ivs_date':
            self.field = 'published'

    def handle_data(self, data):
        compact = ''.join(data.split())
        self.text.append(compact)
        if self.cell is not None:
            self.cell += compact
        if self.field == 'title':
            self.title += compact
        elif self.field == 'published':
            self.published += compact

    def handle_endtag(self, tag):
        if tag in ('small','h2'):
            self.field = None
        if tag in ('td','th') and self.cell is not None:
            self.table[-1].extend([self.cell]*self.span)
            self.cell = None


def parse_notice(body, url, title, day):
    doc = Monthly(body)
    stamp = re.fullmatch(r'\((\d{4})年(\d+)月(\d+)日\)',doc.published)
    month = TITLE.fullmatch(title)
    if doc.title != title or not stamp or not month:
        raise SourceError('市筹公租房标题、发布日期与列表不符')
    published = date(*map(int,stamp.groups()))
    if published > day or (published.year,published.month) != tuple(map(int,month.groups())):
        raise SourceError('市筹公租房公示日异常')
    previous = published.replace(day=1) - timedelta(days=1)
    intro = '面向社会供应的公共租赁住房（公积金房源）信息（数据截至'
    if not doc.table or not doc.table[0] or doc.table[0][0] != intro + str(previous.month) + '月）':
        raise SourceError('市筹公租房数据月份不符合上月月报口径')
    cutoffs = {}
    notes = ''.join(doc.text)
    for company, operator in OPERATORS.items():
        matches = re.findall(re.escape(company) + r'（数据截至(\d+)月(\d+)日）',notes)
        for m,d in matches:
            if operator in cutoffs or int(m)!=previous.month:
                raise SourceError('运营机构截止日重复或与月报月份不符')
            cutoffs[operator] = date(previous.year, int(m), int(d))
    if set(cutoffs) != set(OPERATORS.values()):
        raise SourceError('缺少市筹公租房公示的分运营方数据截止日')
    headers = 0
    prices = {}
    addresses = {}
    raw = 0
    for row in doc.table:
        if not row:
            continue
        if row[0] == '项目名称':
            if row[:3] != ['项目名称','项目地址','房源总套数'] or row[16:18] != [HEADER, '运营机构']:
                raise SourceError('市筹公租房均价列或计价单位变化')
            headers += 1
            continue
        if headers and len(row) > 16:
            raw += 1
        name = row[0]
        if name not in PROJECTS:
            continue
        if not headers or len(row)<=16 or not row[1] or name in prices:
            raise SourceError('市筹公租房项目重复或缺少地址')
        if not re.fullmatch(r'\d+(?:\.\d+)?',row[16]) or float(row[16]) <= 0:
            raise SourceError('市筹公租房没有明确的每平方米月租价格')
        prices[name] = float(row[16])
        if sha256((name + '|' + row[1]).encode('utf8')).hexdigest() != PROJECTS[name][0]:
            raise SourceError('公示项目地址发生变化，请复核')
        addresses[name] = row[1]
    if headers!=2 or not prices:
        raise SourceError('市筹公租房两段表格未完整识别')
    return raw, project_rows(prices, cutoffs, published, url, addresses)


def project_rows(prices,cutoffs,published,url,addresses=None):
    if not url.startswith(INDEX) or not prices:
        raise SourceError('市筹公租房公示链接或均价为空')
    rows = []
    for name,value in prices.items():
        if name not in PROJECTS or type(value) not in (float,int) or not 0 < value < float('inf'):
            raise SourceError('市筹公租房项目或均价需要核验')
        _,operator,district,anchor,ref = PROJECTS[name]
        prefix = addresses[name] + '。' if addresses else ''
        if cutoffs[operator].replace(day=1)!=(published.replace(day=1)-timedelta(days=1)).replace(day=1):
            raise SourceError('市筹公租房截止日与公示月份不符')
        date_value = cutoffs[operator].isoformat()
        point = location(district,anchor,ref)
        rows.append(dict(month=date_value[:7], date=date_value, name=name, district=district,
                         source=SOURCE, url=url, price=value, count=1,
                         kind='公租房', leaseMode='项目', areaBasis='项目公示',
                         evidence='原表平均租金列为元/月·平方米，每项目计一份，不按可供套数加权。',
                         note=f'{prefix}{published} 市筹公租房公示，按运营方截至日归月，含无空房项目。',
                         **point))
    return rows


def read_local(path,day,start,scope):
    rows = []
    seen = set()
    for report in json.loads(path.read_text(encoding='utf-8-sig')):
        published = date.fromisoformat(report['published'])
        if published > day:
            continue
        cutoffs = {k:date.fromisoformat(v) for k,v in report['as_of'].items()}
        for row in project_rows(report['prices'],cutoffs,published,report['url']):
            if start <= date.fromisoformat(row['date']) <= day:
                key = row['name'],row['month']
                if key in seen:
                    raise SourceError('市筹公租房项目均价重复')
                seen.add(key)
                rows.append(row)
    return rows


def collect(client, day, start, scope, pages):
    """The page budget counts individual monthly reports from the current index."""
    links = Monthly(client.get(INDEX)).links
    if not links:
        raise SourceError('市筹公租房列表缺少月报')
    seen = set()
    for title,url in links[:pages]:
        if not url.startswith(INDEX) or url in seen:
            raise SourceError('市筹公租房公示链接重复或不在公示栏目')
        seen.add(url)
        year,month = map(int,TITLE.fullmatch(title).groups())
        if date(year,month,1) <= start:
            break
        raw, rows = parse_notice(client.get(url),url,title,day)
        yield raw, [r for r in rows if start <= date.fromisoformat(r['date']) <= day]
