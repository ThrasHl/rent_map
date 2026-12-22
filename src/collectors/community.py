"""新浪公开租房帖的按日整租挂牌。仅取一页公开卡片，不读联系方式或图片。

read_local(path, day, start, scope) 支持同一公开列表页的本地 HTML，
或由该页面逐卡摘录的 UTF-8 JSON 数组。每条严格含 url、date、text，
text 为删除联系方式和个人资料后的同一条正文摘要。不能跨帖补字段。
原始帖只作为核验输入，输出只包括公开房源必要字段与来源链接。
"""
from datetime import date, datetime
import json
import re
from urllib.parse import urljoin

from lxml import html
from scripts import build
from .sources import SourceError

BASE='https://www.sina.cn'
INDEX=BASE+'/media/7216053347'
SOURCE='其他来源'
# Public place pages explicitly give the station and its entrance walking distance.
_LINKS={
    '凯托大厦':('宜山路','https://ditu.amap.com/place/B00154D110'),
    '和源大楼':('西藏北路','https://www.amap.com/place/B00155MQ68'),
}
_POST=re.compile(r'/news/detail/\d+\.html')
_SIZE=re.compile(r'(?<![\d.])(\d+(?:\.\d+)?)(?:平方米|平米|平方|平|㎡)')
_MONTHLY=re.compile(r'(?<![\d.])(\d+(?:\.\d+)?)(万)?元?[/／]月|月租[:：]?(\d{3,5})(?![\d.万])')
_WHOLE=re.compile(r'整租|[一二三四五六七八九两\d](?:室|房)(?:[一二三四五六七八九两\d]厅|[一二三四五六七八九两\d]卫)|户型[:：]?\d[-/]\d[-/]\d')
_UNSAFE=re.compile(r'合租|单间|非整租|不整租|一间|主卧|次卧|独卫出租|分租|求租|室友|短租|按间|只租|单租|隔断|床位|办公|写字楼|商铺|酒店|车库|工位|日租|周租|另租|各租|起租价|多套|房间出租|合住|拼租|招租客|公摊面积|公用|共用|独立房间|隔间|平分|招合住|每人')
_NONFLAT=re.compile(r'(?:平米|平方米|平|㎡)(?:大?露台|大?花园|小院|阳台|天台|庭院|储藏室|车位|阁楼|赠送|院子|院落|客厅面积|房间面积)|(?:花园|露台|院子|赠送|阳台|套内赠送)(?:面积)?[:：]?\d+(?:\.\d+)?(?:平|㎡)')
_MONTH_FEE=re.compile(r'(?:车位|物业|服务费|停车费|家具|中介费)[:：]?\d+(?:\.\d+)?(?:万)?元?[/／]月')


def _cards(page):
    tree=html.fromstring(page)
    cards=[]
    for node in tree.xpath('//a[@href]'):
        href=node.get('href')
        if not _POST.fullmatch(href):
            continue
        author=node.xpath('.//div[@class="uname"]/text()')
        stamp=node.xpath('.//div[@class="time"]/text()')
        desc=node.xpath('.//div[@class="post-text"]')
        if len(author)!=1 or author[0].strip()!='上海租房全能通':
            continue
        if len(stamp)!=1 or len(desc)!=1:
            raise SourceError('公开房源帖时间或正文标签有变')
        published=datetime.strptime(stamp[0].strip(),'%Y-%m-%d %H:%M').date()
        cards.append(dict(url=urljoin(INDEX,href),date=published.isoformat(),text=desc[0].text_content()))
    if not cards:
        raise SourceError('新浪公开列表未出现已核实的发布账号和房源卡片')
    return cards


def _residences():
    # Only exact, already verified project and station associations may be reused.
    path=build.DATA/'extra_other.json'
    names={}
    if path.is_file():
        for row in build.read(path):
            if row['source']==SOURCE and 'station' in row:
                names.setdefault(row['name'],set()).add(row['station'])
    for name,(station,_) in _LINKS.items():
        names.setdefault(name,set()).add(station)
    return names


def _location(text,known):
    names={n for n in (*build.PLACES,*known) if len(n)>=4 and n in text and not n[0].isdigit()}
    names={n for n in names if not any(n!=m and n in m for m in names)}
    if len(names)!=1:
        return None
    name=names.pop()
    points=build.PLACES.get(name,())
    if len(points)==1:
        p=points[0]
        return dict(name=name,lng=p['lng'],lat=p['lat'],locationUrl='https://www.openstreetmap.org/'+p['osm'])
    if name in _LINKS:
        station,proof=_LINKS[name]
        if station in build.STATIONS:
            return dict(name=name,station=station,locationUrl=proof)
    stations=[s for s in known.get(name,()) if s in build.STATIONS and s in text and
              (s.endswith('站') or any(token in text for token in (s+'站',s+'地铁', '号线'+s,'地铁'+s)))]
    if len(stations)==1:
        return dict(name=name,station=stations[0])
    return None


def extract(cards,day,start):
    known=_residences()
    rows={}
    for card in cards:
        if set(card)!={'url','date','text'} or not all(isinstance(v,str) for v in card.values()):
            raise SourceError('公开帖摘录须逐条包含 url、date、text')
        if not card['url'].startswith(BASE) or not _POST.fullmatch(card['url'][len(BASE):]):
            raise SourceError('公开帖链接未通过核验')
        observed=date.fromisoformat(card['date'])
        if observed.isoformat()!=card['date'] or observed>day:
            raise SourceError('公开帖日期未通过核验')
        if observed<start:
            continue
        text=''.join(card['text'].split()).replace('\u200b','')
        if _UNSAFE.search(text) or _NONFLAT.search(text) or _MONTH_FEE.search(text) or not _WHOLE.search(text):
            continue
        rents={float(m[1] or m[3])*(10000 if m[2] else 1) for m in _MONTHLY.finditer(text)}
        areas={float(v) for v in _SIZE.findall(text)}
        if len(rents)!=1 or len(areas)!=1:
            continue
        rent,area=round(rents.pop(),2),areas.pop()
        if not (area>0 and rent>0):
            continue
        loc=_location(text,known)
        if not loc:
            continue
        month=card['date'][:7]
        key=(month,loc['name'],area,rent)
        if key in rows and rows[key]['date']>=card['date']:
            continue
        row=dict(month=month,date=card['date'],url=card['url'],source=SOURCE,kind='市场挂牌',
                 leaseMode='整租',areaBasis='整套面积',rent=rent,area=area,
                 price=round(rent/area,4),count=1,
                 evidence='同一公开帖列出住宅整套户型、唯一面积与明确月租，未采用房间、露台、庭院或车位报价。',
                 note='新浪公开账号上海租房全能通的住宅挂牌，按原帖日期归月。按原文、地图公开标注的邻近车站或唯一同名住宅定位。',
                 **loc)
        build.validate(row)
        rows[key]=row
    return list(rows.values())


def collect(client,day,start,scope,pages):
    cards=_cards(client.get(INDEX))
    yield len(cards),extract(cards,day,start)


def read_local(path,day,start,scope):
    raw=path.read_text(encoding='utf-8-sig')
    if path.suffix=='.html':
        cards=_cards(raw)
    elif path.suffix=='.json':
        cards=json.loads(raw)
    else:
        raise SourceError('请使用公开帖 HTML 或 JSON 摘录')
    if not isinstance(cards,list) or not cards:
        raise SourceError('公开帖摘录须为非空列表')
    return extract(cards,day,start)
