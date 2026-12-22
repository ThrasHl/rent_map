"""58 同城上海搜索索引。仅接受可核对日期范围和独立挂牌卡片，不直接访问验证页。"""
from datetime import timedelta, date
from pathlib import Path
import re
from urllib.parse import urlsplit

from scripts import build
from .sources import SourceError

BASE = "https://sh.58.com"
SOURCE = "58同城"
AREAS = {
    "黄浦": "黄浦区", "徐汇": "徐汇区", "长宁": "长宁区", "静安": "静安区",
    "普陀": "普陀区", "虹口": "虹口区", "杨浦": "杨浦区", "浦东": "浦东新区",
    "闵行": "闵行区", "宝山": "宝山区", "嘉定": "嘉定区", "松江": "松江区",
    "金山": "金山区", "青浦": "青浦区", "奉贤": "奉贤区", "崇明": "崇明区"
}
CONFLICT = re.compile(
    r"主卧|次卧|单间|一间|室友|合租|隔断|床位|分租|找人|按间|按人|拼租|房中房|独卫|独立卫浴|青年社区|"
    r"独立厨卫|办公室|公寓式办公|写字楼|工位|商铺|工作室|办公楼|工业园|宿舍|多人间|[一二三四五六七八九\d]人间|酒店|无窗"
)


def visible(day, age):
    """Do not assign a publication date to a search crawl or infer a year from MM-DD."""
    if age == "today":
        return {"date": day.isoformat(), "month":day.isoformat()[:7]}
    if age == "yesterday":
        max_age = 2
    elif age == "last week":
        max_age = 14
    elif match := re.fullmatch(r"([2-7]) days ago", age):
        max_age = int(match[1])+1
    else:
        return None
    first, last = day - timedelta(days=max_age), day - timedelta(days=1)
    if first.isoformat()[:7] != last.isoformat()[:7]:
        return None
    return {"observedWithin":[first.isoformat(),last.isoformat()], "month":last.isoformat()[:7]}


def parse_card(day, entry, scope):
    """Read six source fields from a single de-identified, whole-unit card."""
    if len(entry) != 6 or not all(isinstance(t,str) for t in entry):
        raise SourceError("58同城摘录字段数量或类型变化")
    url,age,mode,size,location,cost = entry
    path = urlsplit(url)
    if path.scheme != "https" or path.netloc != "sh.58.com" or path.query or path.fragment or not ("/chuzu/" in path.path or path.path.startswith(("/zufang/","/zfjh/"))):
        raise SourceError("58同城链接不是已核验的上海房源页")
    period = visible(day, age)
    if not period or mode != "整租" or CONFLICT.search(location):
        return
    house = re.fullmatch(r"(\d+)室 (\d+(?:\.\d+)?) ㎡",size)
    subway = re.fullmatch(r"(\S+) (\S+) 距(\d+)号线-(\S+?)(\d+)m",location)
    money = re.fullmatch(r"(\d+)元/月",cost)
    if not house or not money or not subway:
        return
    rooms, area, rent = int(house[1]),float(house[2]),int(money[1])
    if rooms < 1 or area < scope["minArea"] or (rooms == 1 and area >= 100) or rent <= 0:
        return
    line, station, meters = subway[3],subway[4],int(subway[5])
    name = subway[2]
    if station not in build.STATIONS or line not in build.STATIONS[station]["lines"]:
        return
    if "..." in name or "…" in name or meters<1 or meters>2500:
        return
    district = AREAS.get(subway[1])
    center = build.STATIONS[station]
    matches = [p for p in build.PLACES.get(name,()) if build.km(center,p)<=2.5
               and (not district or build.district(p['lng'],p['lat'])==district)]
    if len(matches) == 1:
        p = matches[0]
        loc = dict(lng=p["lng"],lat=p["lat"],locationUrl="https://www.openstreetmap.org/"+p["osm"])
    elif meters <= 1500:
        p = center
        loc = dict(station=station,meters=meters)
    else:
        return
    place = build.district(p["lng"],p["lat"])
    if not place or place in scope["exclude"] or district in scope["exclude"] or (district and place != district):
        return
    if scope["excludeLingang"] and ("临港" in name or place == "浦东新区" and build.south_of_river(p["lng"],p["lat"])):
        return
    low, high = scope["priceRange"]
    if not low <= rent / area <= high:
        return
    row = dict(name=name,source=SOURCE,kind="市场挂牌",url=url,leaseMode="整租",areaBasis="整套面积",
               count=1,bedrooms=rooms,rent=rent,area=area,price=round(rent/area,4),
               district=district or place, **period,**loc,
               evidence=f"同一条整租房源，{size}，{cost}，距{line}号线{station}站约{meters}米。",
               note=f"公开搜索索引于{day.isoformat()}核对，抓取时间标作 {age}。仅作可见快照，未推算发布日期。")
    build.validate(row)
    return row


def parse_index(records, day, scope):
    """One observation per month, place, estate, rent and area. Prefer the individual URL."""
    seen = {}
    for entry in records:
        row = parse_card(day,entry,scope)
        if not row:
            continue
        key = tuple(row.get(k) for k in ("month","district","name","area","rent"))
        rank = ("observedWithin" in row, row["url"].endswith(".shtml"))
        if key not in seen or rank > seen[key][0]:
            seen[key]=(rank,row)
    return [row for _,row in seen.values()]

def read_local(path, day, start, scope):
    """Replay a dated public index extract. Never shift old results into a later month."""
    packet = build.read(Path(path).resolve())
    if not isinstance(packet,dict) or set(packet) != {"checked", "rows"} or not isinstance(packet["rows"],list):
        raise SourceError("58同城索引须含 checked 和 rows")
    checked = date.fromisoformat(packet["checked"])
    if checked > day:
        raise SourceError("58同城索引日期晚于采集日")
    rows = parse_index(packet["rows"],checked,scope)
    return [r for r in rows if date.fromisoformat(r["date"] if "date" in r else r["observedWithin"][0]) >= start]
