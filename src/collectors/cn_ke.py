"""贝壳上海公开租房列表。只读页面明示整租的单套报价。"""
from datetime import date, datetime, timedelta
import json
import re
from urllib.parse import unquote, urljoin

from lxml import html

from scripts import build
from .sources import SourceError

BASE="https://sh.zu.ke.com"
SOURCE="贝壳租房"
INDEX=BASE+"/zufang"
CONFLICT = re.compile(r"合租|分租|主卧|次卧|租一间|个人床位|押金代租|隔断|室友|床位|拼租|写字楼|商铺|宿舍|办公楼|多人间")


def _generation(doc, url, day):
    ids = []
    for data in doc.xpath('//script[@type="application/ld+json"]/text()'):
        item=json.loads(data)
        if isinstance(item,dict) and "@id" in item and unquote(item["@id"])==url:
            ids.append(item)
    if len(ids)!=1:
        raise SourceError("贝壳列表日期元数据缺失")
    created = datetime.fromisoformat(ids[0]["pubDate"]).date()
    updated = datetime.fromisoformat(ids[0]["upDate"]).date()
    if created != updated or updated != day:
        raise SourceError("贝壳页面生成日期与上海采集日不一致")
    return updated


def _card(node, day, start, scope, list_url):
    title_nodes=node.xpath('.//p[@class="content__list--item--title"]/a')
    if len(title_nodes)!=1:
        return
    title = title_nodes[0].text_content().strip()
    expected = '/zufang/'+node.attrib['data-house_code']+'.html'
    if not title.startswith('整租·') or CONFLICT.search(title) or title_nodes[0].get("href")!=expected:
        return
    aside=node.xpath('./a[@class="content__list--item--aside"]')
    if len(aside)!=1 or aside[0].get("href")!=expected or aside[0].get("title")!=title:
        return
    desc=node.xpath('.//p[@class="content__list--item--des"]')
    if len(desc)!=1:
        return
    anchors=desc[0].xpath('./a')
    if len(anchors)!=3:
        return
    district,_,name=[el.text_content().strip() for el in anchors]
    if district in scope["exclude"] or anchors[2].get("title")!=name or not name or not title.startswith('整租·'+name+' '):
        return
    layout = re.match(r"(\d+)室(\d+)厅(?: |$)",title[len(name)+4:])
    parts = [t.strip() for t in desc[0].text_content().split("/")]
    if not layout or len(parts)<4 or not re.fullmatch(r"\d+(?:\.\d+)?㎡",parts[1]) or not re.fullmatch(
            layout[0].strip()+r"\d+卫",parts[3]):
        return
    area, beds, halls = float(parts[1][:-1]),int(layout[1]),int(layout[2])
    if beds < 1 or area < scope['minArea'] or (beds==1 and area>=100):
        return
    price=node.xpath('.//span[@class="content__list--item-price"]')
    if len(price)!=1 or not (amount:=re.fullmatch(r'(\d+)\s*元/月',price[0].text_content().strip())):
        return
    rent = int(amount[1])
    if not scope["priceRange"][0] <= rent/area <= scope["priceRange"][1]:
        return
    labels=node.xpath('.//span[@class="content__list--item--time oneline"]/text()')
    if len(labels)!=1:
        return
    age=labels[0].strip()
    if age=='今天维护':
        when=day
    elif m:=re.fullmatch(r"([1-9]\d*)天前维护",age):
        span=int(m[1])
        if span>3660:
            return
        when=day-timedelta(days=span)
    else:
        return
    if when<start:
        return
    points=[p for p in build.PLACES.get(name,()) if build.district(p['lng'],p['lat'])==district]
    if len(points)!=1:
        return
    p=points[0]
    if scope["excludeLingang"] and ('临港' in name or district=="浦东新区" and build.south_of_river(p["lng"],p["lat"])):
        return
    return dict(source=SOURCE, name=name, district=district, url=BASE+expected, listUrl=list_url,
                kind="市场挂牌", leaseMode="整租", areaBasis="整套面积", count=1,
                bedrooms=beds, halls=halls, area=area, rent=rent, price=round(rent/area,4),
                date=when.isoformat(), month=when.isoformat()[:7],
                lng=p["lng"],lat=p["lat"],locationUrl="https://www.openstreetmap.org/"+p["osm"],
                evidence=f"同一房源编号的整租标题和详情摘要一致，{beds}室{halls}厅，页面所列面积{area:g}㎡，月租{rent}元。",
                note=f"按挂牌维护日期归月。列表生成和更新日期均为{day.isoformat()}，页面标注“{age}”。不代表首发或成交时间。")


def collect(client, day, start, scope, pages):
    url=INDEX
    seen=set()
    for page in range(1,pages+1):
        doc=html.fromstring(client.get(url))
        when=_generation(doc,url,day)
        nav=doc.xpath('//div[@data-el="page_navigation"]')
        cards=doc.xpath('//div[@class="content__list"]/div[@data-el="listItem"]')
        if len(nav)!=1 or int(nav[0].attrib["data-curpage"])!=page or not cards:
            raise SourceError("贝壳房源列表或页码变化")
        rows=[]
        for node in cards:
            row=_card(node,when,start,scope,url)
            if row and row['url'] not in seen:
                seen.add(row['url'])
                rows.append(row)
        yield len(cards), rows
        if page>=pages or page>=int(nav[0].attrib["data-totalpage"]):
            return
        link=nav[0].attrib["data-url"].replace('{page}',str(page+1))
        if link not in nav[0].xpath('following-sibling::ul[1]//a/@href') or not link.startswith('/zufang/'):
            raise SourceError("贝壳无公开下一页链接")
        url=urljoin(url,link)
