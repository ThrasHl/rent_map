"""Shared validation for dated public housing reports. No inferred dates or room quotes."""
from datetime import date
from decimal import Decimal
from html.parser import HTMLParser
from math import isfinite

from scripts import build
from .sources import SourceError


class Visible(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ignored = 0
        self.text = []

    def handle_starttag(self, tag, attrs):
        if tag in ('script', 'style'):
            self.ignored += 1

    def handle_endtag(self, tag):
        if tag in ('script', 'style'):
            self.ignored = max(self.ignored - 1, 0)

    def handle_data(self, data):
        if not self.ignored:
            self.text.append(data)


def visible(html):
    tree = Visible()
    tree.feed(html)
    tree.close()
    return ''.join(''.join(tree.text).split())


def require(text, *phrases):
    if any(phrase not in text for phrase in phrases):
        raise SourceError('公告出处、项目、日期或计价口径变化，需复核原文')


def require_whole(text):
    # Only apply to the inspected article or the isolated Shanghai case.
    if any(term in text for term in ('合租', '床位', '分租', '每人', '整套总面积')):
        raise SourceError('原文不再明确为独立的房源报价')


def single(matches):
    values = list(matches)
    if len(values) != 1:
        raise SourceError('需要且只允许一处无冲突的住宅租金披露')
    return values[0]


def point(day, start, when, *, name, district, source, url, location, evidence,
          station=None, osm=None, price=None, quotes=(), kind='保障性租赁住房'):
    """Unit-price disclosures are a single project observation, never a unit count."""
    asof = date.fromisoformat(when)
    if asof.isoformat() != when or asof > day:
        raise SourceError('披露日期无法核验')
    if asof < start:
        return []
    if (station is None) == (osm is None):
        raise SourceError('定位依据不唯一')
    if station is not None:
        pos = build.STATIONS[station]
        loc = dict(station=station)
    else:
        pos = single(p for p in build.PLACES[name] if p['osm'] == osm)
        loc = dict(lng=pos['lng'], lat=pos['lat'], precision='小区')
    if build.district(pos['lng'], pos['lat']) != district:
        raise SourceError('项目定位与行政区不一致')
    if (price is None) == (not quotes):
        raise SourceError('项目单价与单套报价必须二选一')
    count = 1
    if quotes:
        if len({a for a, _ in quotes}) != len(quotes):
            raise SourceError('相同户型出现重复或冲突报价')
        if any(not (isfinite(a) and isfinite(r) and a > 0 and r > 0) for a, r in quotes):
            raise SourceError('未取得有效的整套面积和月租')
        count = len(quotes)
        price = sum(Decimal(str(r)) / Decimal(str(a)) for a, r in quotes) / count
        evidence += ' ' + '、'.join(f'{a}㎡约{r}元/月' for a, r in quotes) + '。'
        if count > 1:
            evidence += '各户型按单价等权平均。'
    row = dict(name=name, date=when, month=when[:7], district=district,
               source=source, kind=kind, url=url, count=count, price=round(float(price), 4),
               locationUrl=location, note=evidence, leaseMode='项目', areaBasis='项目公示',
               evidence=evidence, **loc)
    build.validate(row)
    return [row]
