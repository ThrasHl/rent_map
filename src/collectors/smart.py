"""SmartShanghai entire apartments. A relative posting age never defines a historical day."""
import re

from scripts import build
from .rentals import (PARTIAL, SHORT, calendar_day, document, one, pages_of_offers,
                      quote, text_of, verified_site_links)
from .sources import SourceError

BASE = 'https://www.smartshanghai.com'
INDEX = BASE + '/housing/apartments-rent/'
SOURCE = 'SmartShanghai'
# Local OSM labels plus exact spellings used by this site.
NAMES = build.read("station_names.json")
NAMES.update({'Caoxi Rd': '漕溪路',
 'Changping Rd': '昌平路',
 'Changshou Rd': '长寿路',
 'Changshu Rd': '常熟路',
 'Fangdian Rd': '芳甸路',
 'Hanzhong Rd': '汉中路',
 'Hengshan Rd': '衡山路',
 'Hongqiao Rd': '虹桥路',
 'Jiangning Rd': '江宁路',
 'Jiangsu Rd': '江苏路',
 'Jiaotong University': '交通大学',
 'Jiashan Rd': '嘉善路',
 'Jinshajiang Rd': '金沙江路',
 'Longde Rd': '隆德路',
 'Longxi Rd': '龙溪路',
 'Loushanguan Rd': '娄山关路',
 'Middle Huaihai Rd': '淮海中路',
 'Qufu Rd': '曲阜路',
 'Shangcheng Rd': '商城路',
 'Shuicheng Rd': '水城路',
 'Songyuan Rd': '宋园路',
 'South Shaanxi Rd': '陕西南路',
 'West Nanjing Rd': '南京西路',
 "West Yan'An Rd": '延安西路',
 'Xintiandi': '一大会址·新天地',
 'Zhaojiabang Rd': '肇嘉浜路',
 'Zhenping Rd': '镇坪路',
 'Zhongtan Rd': '中潭路'})

DISTRICTS = {
    'Changning':'长宁区', 'Putuo':'普陀区', 'Xuhui':'徐汇区', "Jing'an District":'静安区',
    'Pudong':'浦东新区', 'Huangpu':'黄浦区', 'Minhang':'闵行区', 'Hongkou':'虹口区',
}


def listing(doc,number):
    return verified_site_links(doc,'//article/a[@class="card-link"]/@href',INDEX,
                               '/housing/apartments-rent/',number,numeric=True)


def parse_detail(page,url,day,start):
    # Manual review on 2026-12-20: Sanhe Garden was listed as a one-bedroom flat
    # with exactly 10 sqm but no evidence to tell a room from the entire home.
    if url == INDEX+'1716105':
        return None
    doc = document(page)
    heading = one(doc.xpath('//title/text()'))
    block = one(doc.xpath('//div[@class="listing-page_essentials"]'))
    if not heading or block is None:
        raise SourceError('SmartShanghai 房源标题或价格区变化')
    details = one(doc.xpath('//div[@class="listing-page__details-list two-col"]'))
    if details is None or not heading.endswith(' - Apartments | SmartShanghai'):
        return None
    values = [text_of(x) for x in details.xpath('.//div[@class="value"]')]
    if 'Type: Apartments' not in values or PARTIAL.search(heading+' '+' '.join(values)):
        return None
    parts = [v.strip() for v in block.xpath('.//div[@class="info-item"]/div/text()')]
    area = one([v for v in parts if v.endswith(' sqm')])
    size = re.fullmatch(r'(\d+(?:\.\d+)?) sqm',area or '')
    beds = one([v for v in parts if re.fullmatch(r'\d+ Bed',v)])
    monthly = one(block.xpath('.//span[@class="housing-price__current"]/text()'))
    rent = re.fullmatch(r'¥(\d{1,3}(?:,\d{3})+|\d+) / Month',(monthly or '').strip())
    if not size or not beds or not rent:
        return None
    drops = block.xpath('.//span[@class="housing-price__drop-label"]/text()')
    if drops:
        label = (one(drops) or '').strip()
        if not label.startswith('Price dropped '):
            return None
        when = calendar_day(label.removeprefix('Price dropped '),SHORT)
        note = '按平台明确的降价日和降价后整套挂牌价归月。'
    else:
        when = day
        note = '采集日可见的挂牌快照，未据相对发布时间回填历史。'
    if not when or not start<=when<=day:
        return None
    district = one([v[10:].strip() for v in doc.xpath('//a[@class="tag"]/text()') if v.startswith('District: ')])
    walk = one(details.xpath('.//span[@class="metro-walk"]/text()'))
    station = re.fullmatch(r'(\d+) mins? walk to (.+)',(walk or '').strip())
    lines = set(details.xpath('.//span[@class="metro-line-badge"]/text()'))
    if not station or district not in DISTRICTS or not 0<int(station[1])<=18:
        return None
    name = NAMES.get(station[2])
    if name not in build.STATIONS or set(build.STATIONS[name]['lines'])!=lines:
        return None
    note += f'平台标注步行至{name}站约 {station[1]} 分钟。'
    if 'Short-Term' in heading:
        note += '该条为短租。'
    return quote(SOURCE,url,when,int(rent[1].replace(',','')),size[1],
                 dict(name=name+'站附近',station=name,district=DISTRICTS[district]),
                 note,'整套公寓分类、卧室数、整套月租及同条住宅面积，站名和线路已核对。')


def collect(client,day,start,scope,pages):
    yield from pages_of_offers(client,day,start,pages,INDEX,listing,parse_detail)
