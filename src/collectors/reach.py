"""Reach Home apartment listings, checked against both the price panel and the map feature."""
from decimal import Decimal
from math import isfinite
import re
from urllib.parse import unquote

from scripts import build
from .rentals import (PARTIAL, calendar_day, document, one, pages_of_offers,
                      quote, residential_point, text_of, verified_site_links)
from .sources import SourceError

BASE = 'https://www.movejia.com'
INDEX = BASE + '/listings/apartments/'
SOURCE = 'Reach Home'
REGIONS = {
    'Jing An District':'静安区','Huang Pu District':'黄浦区','Pudong New District':'浦东新区',
    'Xu Hui District':'徐汇区','Chang Ning District':'长宁区','Hong Kou District':'虹口区',
    'Pu Tuo District':'普陀区','Min Hang District':'闵行区',
}


def listing(doc,number):
    return verified_site_links(doc,'//div[@class="property_listing property_unit_type1 "]//a/@href',
                               INDEX,'/properties/',number)


def locate(compound,region,marker,url):
    """Prefer an unambiguous Chinese name. Otherwise retain only station-level precision."""
    district = REGIONS.get(region)
    if not district or not compound:
        return None
    # The site's map marker was checked against the OSM centres of 达安花园、汇峰鼎园、大同花园.
    point = dict(lat=float(marker.attrib['data-cur_lat']),lng=float(marker.attrib['data-cur_long']))
    if not all(isfinite(z) for z in point.values()) or build.district(point['lng'],point['lat'])!=district:
        return None
    chinese = one(re.findall(r'[（(]([\u4e00-\u9fff]{2,})[）)]',compound))
    matches = [p for p in build.PLACES.get(chinese, ()) if build.district(p['lng'],p['lat'])==district]
    if len(matches)==1 and build.km(point,matches[0])<=.3:
        return dict(district=district,**residential_point(matches[0]))
    nearby = [p for p in build.STATIONS.values() if build.km(p,point)<=1.5 and
              build.district(p['lng'],p['lat'])==district]
    if not nearby:
        return None
    nearest = min(nearby,key=lambda p:build.km(p,point))
    distance = build.km(nearest,point)
    # Road/house number strings are not community names. Use the station label only.
    name = nearest['name']+'站附近' if re.match(r'No\.\d',compound) else (chinese or compound)
    return dict(name=name,district=district,locationUrl=url,
                station=nearest['name'],meters=round(1000*distance))


def parse_detail(page,url,day,start):
    doc = document(page)
    heading = one(doc.xpath('//h1[@class="entry-title entry-prop"]'))
    info = one(doc.xpath('//div[@id="accordion_property_details_collapse"]'))
    if info is None or heading is None or one(doc.xpath('//link[@rel="canonical"]/@href'))!=url:
        raise SourceError('Reach Home 房源详情或原始地址变化')
    marker = one(doc.xpath('//div[@class="googleMap_shortcode_class"]'))
    desc = one(doc.xpath('//div[@id="wpestate_property_description_section"]'))
    if marker is None or desc is None:
        return None
    title, text = text_of(heading), text_of(desc)
    if PARTIAL.search(title+' '+text) or title!=marker.get('data-title'):
        return None
    updated = one(doc.xpath('//li[@class="first_overview_date"]/text()'))
    when = calendar_day((updated or '').strip())
    if not when or not start<=when<=day:
        return None

    def entry(css):
        item = one(info.xpath('./div/div/div[@class=$value]',value='listing_detail col-md-4 '+css))
        return text_of(item) if item is not None else ''

    if entry('propertyid_display')!='Property Id: '+marker.attrib['data-post_id']:
        return None
    beds = re.fullmatch(r'Bedrooms: (\d+)',entry('property_default_bedrooms'))
    if not beds or marker.get('data-rooms')!=beds[1]:
        return None
    size = re.fullmatch(r'Property Size: (\d+(?:\.\d+)?) m2',entry('property_default_property_size'))
    amount = re.fullmatch(r'Price: ¥ (\d{1,3}(?:\.\d{3})+|\d+) /month',entry('property_default_price'))
    rental = re.match(r'(\d+)-Bedroom Apartment for Rent in ',title)
    label = re.match(r'(\d+(?:\.\d+)?)K per month\b',title)
    if not size or not amount or not (rental or label):
        return None
    rent,area = int(amount[1].replace('.','')), Decimal(size[1])
    units = re.fullmatch(r'<span>(\d+(?:\.\d+)?) m<sup>2</sup></span>',unquote(marker.get('data-size','')))
    if not units or Decimal(units[1])!=area or marker.get('data-clean_price')!=str(rent):
        return None
    if rental:
        if rental[1]!=beds[1]:
            return None
        body_size = one(re.findall(r'\b(?:Area|Floor area): (\d+(?:\.\d+)?) sqm\b',text))
        body_rent = one(re.findall(r'\bMonthly rent: RMB (\d{1,3}(?:,\d{3})+|\d+)(?: / month)?\.', text))
        if not body_size or not body_rent or Decimal(body_size)!=area or int(body_rent.replace(',',''))!=rent:
            return None
        proof = '整套公寓挂牌的正文人民币月租和面积与报价栏及地图信息一致。'
    else:
        title_area = one(re.findall(r'\b(\d+(?:\.\d+)?)sqm\b',title))
        if (marker.get('data-single-first-type')!='Apartment' or Decimal(label[1])*1000!=rent
                or not title_area or Decimal(title_area)!=area):
            return None
        proof = '公寓整套标题月租、面积与报价栏及地图信息一致。'
    region = one(doc.xpath('//div[@id="accordion_property_address_collapse"]'
                           '//div[@class="listing_detail   wpresidence-detail-city col-md-4"]/a/text()'))
    compound = entry('compound-name').removeprefix('Compound Name: ').strip()
    position = locate(compound,region,marker,url)
    if not position:
        return None
    note = '按页面更新日归月，偏中高端。'
    if 'station' in position:
        note += f"据公开房源地图标记关联同区最近的{position['station']}站，直线约 {position['meters']} 米，仅按站点统计。"
    else:
        note += '同区同名小区唯一，房源图标与小区位置核对。'
    return quote(SOURCE,url,when,rent,area,position,note,proof)


def collect(client,day,start,scope,pages):
    yield from pages_of_offers(client,day,start,pages,INDEX,listing,parse_detail)
