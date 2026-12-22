"""Build the offline public demo from OSM assets and deterministic synthetic rents only."""
from __future__ import annotations

from calendar import monthrange
from datetime import date
from html.parser import HTMLParser
import json
from math import cos, sin
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
# Names are explicit. Neither the local rent snapshot nor any source caches are inputs.
GEO = {"web/data/basemap.js": "BASEMAP", "web/data/metro.js": "METRO"}
GENERATED = {"web/data/rent.js", "web/simulation.html", "index.html"}
CODE = {
    "web/style.css", "web/app.js", "web/map.js", "web/statistics.js",
    "web/explore.js", "web/explore.css", "web/quality.js", "web/quality.css",
    "web/transit.js", "web/transit.css", "web/decision.js", "web/decision.css",
    "web/areas.js", "web/areas.css", "web/dualmaps.js", "web/dualmaps.css",
}
RENT_JS = "web/data/rent.js"
NOTICE = """<p id="demo-notice"><strong>模拟数据</strong>所有租金均为程序生成，仅供体验功能。<a href="web/simulation.html" target="_blank" rel="noopener">生成说明 ↗</a></p>"""
DEMO_STYLE = """<style>
body{display:flex;flex-direction:column}
body>header{flex:none}
body>main{flex:1;min-height:0}
#demo-notice{flex:none;text-align:center;padding:5px 4px;background:#fff4d8;
  font:13px/1.5 "Segoe UI","Microsoft YaHei",sans-serif;color:#764409;border-bottom:1px solid #ecd4a6}
#demo-notice strong{margin-right:10px;color:#663400}
#demo-notice a{margin-left:10px;text-decoration:underline;text-underline-offset:2px}
@media(max-width:470px){#demo-notice{font-size:11px}#demo-notice a{margin-left:5px}#demo-notice strong{margin-right:5px}}
</style>"""
EXPLANATION = """<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>模拟数据生成说明 · 上海租金地图</title>
<style>body{font:16px/1.85 system-ui,sans-serif;color:#162542;max-width:42em;margin:5vh auto;padding:0 1.5em}
h1{font-size:1.55em}a{color:#2253cf}strong{color:#854600}</style></head><body>
<a href="../index.html">← 返回地图</a><h1>模拟数据生成说明</h1>
<p><strong>演示中的价格、房屋、来源、成交日期、异常和走势均为模拟数据。</strong>
没有使用商业平台房源。数值用于演示交互，不能用于判断市场价格、比较地段或作出租房决定。</p>
<p>脚本按站点序号和月份生成价格、面积和户型，站旁的模拟小区由站点坐标偏移得到。
标注为户型估算的单间按卧室数和厅权重折算。演示中有意保留部分重复挂牌、未标明出租方式和高价记录，方便检查质量工具。</p>
<p>仅底图、行政区和轨道交通使用真实地理资料。数据来自
<a href="https://www.openstreetmap.org/copyright">© OpenStreetMap contributors</a>，
适用 <a href="https://opendatacommons.org/licenses/odbl/1-0/">ODbL 1.0</a>。</p>
</body></html>
"""


class Assets(HTMLParser):
    """Only literal links declared by the project entrypoint are eligible."""
    def __init__(self):
        super().__init__()
        self.files = set()

    def handle_starttag(self, tag, attrs):
        props = dict(attrs)
        if tag == "script":
            url = props.get("src")
        elif tag == "link" and props.get("rel") == "stylesheet":
            url = props.get("href")
        else:
            return
        if url not in CODE and url not in GEO and url != RENT_JS:
            raise ValueError(f"未审核的演示资源 {url!r}")
        self.files.add(url)


def demo_html(source):
    assets = Assets()
    assets.feed(source)
    required = {RENT_JS, "web/app.js", "web/map.js", "web/style.css", *GEO}
    if not required <= assets.files:
        raise ValueError("页面缺少基础组件")
    for marker in ("<title>", "</head>", "<body>"):
        if source.count(marker) != 1:
            raise ValueError(f"请核对入口模板 {marker}")
    html = source.replace("<title>", "<title>模拟数据 · ").replace("</head>", DEMO_STYLE + "\n</head>")
    html = html.replace("<body>", "<body>\n" + NOTICE)
    return html, assets.files - {RENT_JS}


def on_land(x, y, ring):
    inside = False
    a, b = ring[-1]
    for c, d in ring:
        if (b > y) != (d > y) and x < (c-a)*(y-b)/(d-b)+a:
            inside = not inside
        a, b = c, d
    return inside


def locator(districts, excluded, river):
    polygons = []
    for d in districts:
        if d["name"] in excluded:
            continue
        for outer, *holes in d["polygons"]:
            xs, ys = zip(*outer)
            polygons.append((d["name"], min(xs), max(xs), min(ys), max(ys), outer, holes))
    # Match RentMap's map mask and keep the original full rail layer.
    edge = [*river, [river[-1][0], 30], [river[0][0], 30]] if river else []

    def find(x, y):
        for district, west, east, south, north, outer, holes in polygons:
            if west <= x <= east and south <= y <= north and on_land(x, y, outer):
                if any(on_land(x, y, h) for h in holes):
                    continue
                if district == "浦东新区" and edge and on_land(x, y, edge):
                    return None
                return district
        return None
    return find


def periods(start, end):
    day, stop = date.fromisoformat(start), date.fromisoformat(end)
    if day > stop:
        raise ValueError("演示时间区间无效")
    while day <= stop:
        last = min(stop, day.replace(day=monthrange(day.year, day.month)[1]))
        yield day, (last-day).days+1
        if last == stop:
            break
        day = date.fromordinal(last.toordinal()+1)


def simulate(scope, river, districts, stations):
    """Make artificial offers without sampling a private dataset or using current time."""
    district_at = locator(districts, scope["exclude"], river if scope["excludeLingang"] else [])
    periods_list = list(periods(scope["start"], scope["end"]))
    rows = []
    pair = 0
    for j, station in enumerate(stations):
        x, y = station["lng"], station["lat"]
        district = district_at(x, y)
        if not district:
            continue
        code = f"{j+1:03}"
        point = dict(name=f"模拟小区 {code}", lng=x, lat=y, district=district, precision="小区")
        ax, ay = round(x + .003*cos(j), 6), round(y + .003*sin(j), 6)
        if j % 4 and district_at(ax, ay) == district:
            point.update(lng=ax, lat=ay)
        else:
            point.update(station=station["name"], precision="站点", name=f"模拟公寓 {code}")
        # Smooth fictitious variation across the city, without fitting actual rents.
        base = 96 + 27*cos(29*x) + 35*sin(20*y)
        for m, (first, duration) in enumerate(periods_list):
            seed = 11*j + 7*m
            stamp = date.fromordinal(first.toordinal()+seed % duration).isoformat()
            common = dict(point, date=stamp, month=stamp[:7], count=1,
                          note="模拟数据，仅供功能演示。", evidence="日期、面积和金额均由固定公式生成。")
            unit = base + 10*sin(j+m*.7) + m%6
            area = 42 + (seed % 55)
            rent = round(unit*area/50)*50
            if j%53 == 0 and not m%3:
                rent = 345*area
            whole = dict(common, source="模拟平台甲" if j%2 else "模拟平台乙",
                         kind="市场挂牌", bedrooms=1+area//45, halls=1,
                         rent=rent, area=area, price=round(rent/area,4),
                         leaseMode="整租", areaBasis="整套面积")
            rows.append(whole)
            if j%9 == 1 and point["precision"] == "小区":
                pair += 1
                whole["jointQuote"] = pair
                rows.append(dict(whole, source="模拟联合挂牌"))
            if (j+m)%3 == 0:
                if j%2:
                    total, rooms, halls = 100 + j%24, 3+j%2, 1+m%2
                    a = total / (rooms + scope["hallWeight"]*halls)
                    basis = dict(totalArea=total, bedrooms=rooms, halls=halls, areaBasis="户型估算",
                                 hallWeight=scope["hallWeight"])
                else:
                    a = 16 + seed%13
                    basis = dict(roomArea=a, areaBasis="房间面积")
                cost = round((unit + 26)*a/10)*10
                rows.append(dict(common, source="模拟合租", kind="市场挂牌", leaseMode="合租",
                                 rent=cost, area=a, price=round(cost/a,4), **basis))
            if (j+m)%2 == 0:
                signed = round(.92*rent)
                mode, label = ("未注明", "平台面积") if j%7 == 0 else ("整租", "整套面积")
                rows.append(dict(common, source="模拟签约", kind="市场成交", leaseMode=mode,
                                 areaBasis=label, rent=signed, area=area, price=round(signed/area,4)))
            if j%11 == 0:
                rows.append(dict(common, source="模拟项目", kind="公租房" if j%2 else "保障性租赁住房",
                                 leaseMode="项目", areaBasis="项目公示", price=round(27+unit*.32,2)))
    rows.sort(key=lambda r: (r["date"], r["name"], r["source"]))
    for i, row in enumerate(rows,1):
        row["url"] = f"web/simulation.html#sample-{i}"
    if not rows:
        raise ValueError("演示缺少可用区域")
    return {"demo": True, "scope": scope, "river": river, "rows": rows}


def public_app(source):
    """Remove real-source notes and project examples, including unreachable UI branches."""
    out = []
    skip, removed = False, 0
    for line in source.splitlines(keepends=True):
        if line.strip() == "// BEGIN PRIVATE GUIDE":
            if skip:
                raise ValueError("正式资料说明标记不允许嵌套")
            skip = True
        elif line.strip() == "// END PRIVATE GUIDE":
            if not skip:
                raise ValueError("正式资料说明缺少开始标记")
            skip = False
            removed += 1
        elif not skip:
            out.append(line)
    if skip or removed < 2:
        raise ValueError("请确认正式资料说明和来源备注的剔除标记完整")
    return "".join(out)


def public_files(root):
    """Build everything in memory. Never inspect web/data/rent.js or private inputs."""
    def read(name):
        path = root / name
        if path.resolve() != path:
            raise ValueError(f"演示输入必须是项目内的普通文件 {name}")
        return path.read_text(encoding="utf-8-sig")

    html, assets = demo_html(read("index.html"))
    files = {"index.html": html, "web/simulation.html": EXPLANATION}
    for asset in sorted(assets):
        files[asset] = public_app(read(asset)) if asset == "web/app.js" else read(asset)
    maps = {}
    for filename, variable in GEO.items():
        source = files[filename].strip()
        prefix = f"window.{variable}="
        if not source.startswith(prefix) or not source.endswith(";"):
            raise ValueError(f"地图数据格式变化 {filename}")
        maps[variable] = json.loads(source[len(prefix):-1])
    config = json.loads(read("data/scope.json"))
    scope = {k: config[k] for k in ("start", "end", "exclude", "excludeLingang", "minArea",
                                    "priceRange", "hallWeight")}
    river = json.loads(read("data/basemap_dazhi.json"))
    generated = simulate(scope, river, maps["BASEMAP"]["districts"], maps["METRO"]["stations"])
    files[RENT_JS] = "window.RENT=" + json.dumps(
        generated, ensure_ascii=False, allow_nan=False, separators=(",", ":")) + ";\n"
    check_links(files)
    return files


def check_links(files):
    """Allow the documented geographic attribution links, never real listing domains."""
    import re
    from urllib.parse import urlsplit
    allowed = {"www.openstreetmap.org", "download.geofabrik.de", "opendatacommons.org",
               "ovp.dresel.systems", "liuyan.people.com.cn", "www.shanghai.gov.cn",
               "www.lingang.gov.cn"}
    for name, text in files.items():
        if name != RENT_JS and "window.RENT=" in text:
            raise ValueError(f"演示资源含非生成租金 {name}")
        for address in re.findall(r'https?://[^/\s"\'<>]+', text):
            if urlsplit(address).hostname not in allowed:
                raise ValueError(f"发现未审核的外部地址 {name} {address}")


def publish(root=ROOT):
    """Only publish the allowlisted tree, refusing extra files or linked directories."""
    root = root.resolve()
    work = root / "work"
    destination = work / "demo"
    if destination.resolve() != destination:
        raise ValueError("请使用项目内独立演示目录")
    files = public_files(root)
    dirs = {"web", "web/data"}
    if destination.exists():
        for child in destination.rglob("*"):
            name = child.relative_to(destination).as_posix()
            if child.resolve() != child or name not in (dirs if child.is_dir() else files):
                raise ValueError(f"演示目录含额外文件或链接，停止构建 {name}")
    work.mkdir(exist_ok=True)
    with TemporaryDirectory(prefix="demo-build-", dir=work) as tmp:
        staging = Path(tmp)
        for name, text in files.items():
            target = staging / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf8", newline="\n")
        # Existing known files are replaced individually, landing page last.
        # Unrecognised files are never modified, moved or deleted.
        (destination/"web"/"data").mkdir(parents=True, exist_ok=True)
        for name in sorted(files, key=lambda f: f == "index.html"):
            (staging / name).replace(destination / name)
    return destination


if __name__ == "__main__":
    print("模拟数据演示版", publish() / "index.html")
