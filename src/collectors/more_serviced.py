"""Read explicit per-layout prices from verified, dated annual-lease price tables."""
from datetime import date
from decimal import Decimal
import re

from scripts import build
from .sources import SourceError

BASE = 'https://shanghaiservicedapartments.com'
URL = BASE+'/news/237.html'
SOURCE = '上海酒店式公寓出租网'
PROJECT = '驻在星耀服务式公寓'
META = '附近地铁：3/4号线宝山路站8号线中兴路站'
LAYOUT = {'Studio':1, '一房':1, '二房':2}


def tight(node):
    return ''.join(node.text_content().split())


def parse(content, day, start, scope):
    from lxml import html
    tree = html.fromstring(content)
    articles = tree.xpath('//div[@class="article-container"]')
    if len(articles) != 1:
        raise SourceError('缺少上海酒店式公寓独立文章')
    article = articles[0]
    title, = article.xpath('./h1[@class="article-title"]')
    meta, = article.xpath('./div[@class="article-meta"]/span[@class="article-date"]')
    body, = article.xpath('./div[@class="article-content"]')
    text = tight(body)
    if (PROJECT not in tight(title) or PROJECT+'价格表：' not in text or META not in text
            or '静安区虬江路931号' not in text or '合租' in text or '分租' in text):
        raise SourceError('项目、租法、地址或站点依据变化')
    when = date.fromisoformat(tight(meta).removeprefix('时间：'))
    if when > day:
        raise SourceError('公寓报价发布日期晚于采集日')
    # The page explicitly lists both stations. Use the first as a single anchor.
    station = '宝山路'
    point = build.STATIONS[station]
    district = build.district(point['lng'], point['lat'])
    if district != '静安区':
        raise SourceError('文章与站点行政区不一致')
    if district in scope['exclude'] or when < start:
        return 0, []
    data = [[tight(cell) for cell in p.xpath('./span')] for p in body.xpath('./p')]
    header = ['房型', '面积（M²）', '年租月租金']
    if data.count(header) != 1:
        raise SourceError('缺少房型、面积、年租月租金表头')
    i = data.index(header)+1
    rows = []
    for layout, record in zip(LAYOUT, data[i:i+len(LAYOUT)], strict=True):
        if len(record)!=3 or record[0]!=layout:
            raise SourceError('上海酒店式公寓房型表结构变化')
        _, size, monthly = record
        # Reject ranges, approximate areas and minimum advertised prices.
        if not re.fullmatch(r'\d+(?:\.\d+)?',size) or not re.fullmatch(r'\d+(?:\.\d+)?万',monthly):
            continue
        if layout+size+'平米' not in text:
            continue
        area = float(size)
        rent = float(Decimal(monthly[:-1])*10000)
        if area<=0 or rent<=0:
            raise SourceError('公寓租金或面积非正')
        row = dict(name=PROJECT, source=SOURCE, url=URL, month=when.isoformat()[:7],
                   date=when.isoformat(), kind='市场挂牌', count=1, area=area,
                   rent=rent, price=round(rent/area,4), bedrooms=LAYOUT[layout],
                   district=district, station=station, precision='站点',
                   leaseMode='整租',areaBasis='整套面积',
                   note='服务式公寓整套户型的年租月报价，按文章发布日计。原文列宝山路站及中兴路站，按前者近似定位，未提供站距。',
                   evidence=f'户型表「{layout}」{area:g} ㎡，年租每月 {monthly}元。户型图注同时标明该面积。')
        build.validate(row)
        rows.append(row)
    return len(LAYOUT), rows


def collect(client, day, start, scope, pages):
    if pages > 0:
        yield parse(client.get(URL), day, start, scope)
