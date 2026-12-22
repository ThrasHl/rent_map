"""自如寓。按访问日记录明示整租的独立公寓单位，只读取可租房间的逐项价格。"""
from collections import deque
from datetime import date
import re
from urllib.parse import urljoin

from lxml import html

from scripts import build
from .sources import SourceError

BASE = "https://www.ziroomapartment.com"
ROOT = BASE + "/houseType/getDetail/"
SOURCE = "自如寓"
# Each seed and the location phrase come from the corresponding public room page.
PROJECTS = {
    "闵行十月伴自如里": ("2c92bfab7fb48ef2017fcf3ffefb467f", "闵行区", "北桥", "十月伴自如里位于北松公路658号，距5号线北桥站1.5km"),
    "中山北路自如寓": ("2c92b9c1902a566a0190a660b007427f", "静安区", "中山北路", "近地铁1号线中山北路站"),
    "镇坪路乐巢自如寓": ("2c92a2af866e4d5c01867360bf900fc1", "普陀区", "镇坪路", "换乘站镇坪路地铁站"),
    "宜山路自如寓": ("2c92979b8c472d95018c5690fd262418", "徐汇区", "宜山路", "近地铁3、4、9号线宜山路站"),
    "龙漕路自如寓": ("2c9236938f5d2137018f914573fc2842", "徐汇区", "龙漕路", "地铁3/12号线龙漕路站"),
    "共和新路府邸自如寓Lite": ("2c929a857e6ae41a017e71b1d9590e76", "静安区", "中山北路", "地铁1号线中山北路站700m"),
    "虹口足球场自如寓": ("2c929c9e8316d7b701831c077b100bfe", "虹口区", "虹口足球场", "近虹口足球场地铁站"),
    "汶水路来福里自如寓Lite": ("2c9216b993ba28f301942ac1828002df", "静安区", "汶水路", "近地铁1号线汶水路站"),
    "康桥自如寓": ("2c92a19d82edf4340182f1a68c6a05f5", "浦东新区", "康新公路", "紧邻地铁11号线康新公路站"),
    "真如梅岭北路自如友寓": ("2c92b9c1902a566a019090e3a0586360", "普陀区", "梅岭北路", "近地铁15号线梅岭北路站"),
}
SHARED = re.compile(r"合租|分租|拼租|床位|多人间|[0-9一二三四五六七八九两]人间|隔断|室友|单间出租|主卧|次卧|按人|每人|宿舍|房中房|只租一间")


def parse(text, url, day, project):
    doc = html.fromstring(text)
    _, district, station, phrase = PROJECTS[project]
    if doc.xpath('//div[@class="Z_village_info"]/h3/text()') != [project]:
        raise SourceError("自如寓项目与房型页不一致")
    descriptions = doc.xpath('//meta[@name="description"]/@content')
    if (len(descriptions) != 1 or (project != "闵行十月伴自如里" and "上海市"+district not in descriptions[0]) or
            phrase not in descriptions[0] or station not in build.STATIONS):
        raise SourceError("自如寓项目地址或地铁定位依据变化")
    available = doc.xpath('//div[@id="available"]')
    if len(available) != 1:
        raise SourceError("自如寓可租房间区块变化")
    cards = available[0].xpath('./div[@class="Z_info_body"]/ul[@class="rent_list clearfix"]/li')
    if not cards and "已满房" not in available[0].text_content():
        raise SourceError("自如寓可租房间列表为空且无满房提示")
    links = []
    for a in doc.xpath('//div[@id="more"]//ul[@class="rent_list clearfix type-b"]/li/a[@href]'):
        link = urljoin(url, a.get("href"))
        label = a.text_content()
        if (link.startswith(ROOT) and link.endswith(".html") and "已满房" not in label
                and "整租" in label and not SHARED.search(label)):
            links.append(link)
    titles = doc.xpath('//title/text()')
    if len(titles) != 1 or not titles[0].startswith(project+" "):
        raise SourceError("自如寓标题变化")
    title = titles[0][len(project)+1:]
    if not re.fullmatch("整租1居·"+re.escape(project)+"·[^·]+-自如网", title) or SHARED.search(title+descriptions[0]):
        return len(cards), [], links
    rows = []
    seen = set()
    for card in cards:
        if SHARED.search(card.text_content()):
            continue
        price = [v.strip() for v in card.xpath('./div[@class="top"]/div[@class="price"]/span/text()')]
        size = card.xpath('./p[@class="center"]/span[1]/text()')
        status = card.xpath('./span[@class="bottom"]/text()')
        if len(price) != 3 or price[0] != "¥" or price[2] != "/月" or len(size) != 1 or len(status) != 1:
            raise SourceError("自如寓可租房间的单位或结构变化")
        area = re.fullmatch(r"面积(\d+(?:\.\d+)?)㎡", size[0])
        if not area or not re.fullmatch(r"\d+(?:\.\d+)?", price[1]):
            continue
        state = status[0].strip()
        expected = re.fullmatch(r"可预订·预计(\d{4}-\d\d-\d\d)日可入住", state)
        if state != "可签约·随时入住" and not (expected and date.fromisoformat(expected[1]) >= day):
            continue
        area, rent = float(area[1]), float(price[1])
        if not 0 < area < 100 or rent <= 0 or (rent,area) in seen:
            continue
        seen.add((rent,area))
        row = dict(source=SOURCE, name=project, url=url, district=district, station=station,
                   kind="市场挂牌", leaseMode="整租", areaBasis="整套面积", count=1,
                   rent=rent, area=area, price=round(rent/area,4),
                   date=day.isoformat(), month=day.isoformat()[:7],
                   note=f"采集日可见挂牌，{state}。服务费另计。按项目关联站点定位。同房型同面积同价仅记一份。",
                   evidence=f"{title.removesuffix('-自如网')}。同一可租单位的人民币月租与面积。项目说明写明{phrase}。")
        if project == "共和新路府邸自如寓Lite":
            row["meters"] = 700
        if project == "闵行十月伴自如里":
            row["meters"] = 1500
        rows.append(row)
    return len(cards), rows, links


def collect(client, day, start, scope, pages):
    queue = deque((project,ROOT+values[0]+".html") for project,values in PROJECTS.items()
                  if values[1] not in scope["exclude"])
    seen = {url for _, url in queue}
    for _ in range(pages):
        if not queue:
            return
        project, url = queue.popleft()
        count, rows, links = parse(client.get(url), url, day, project)
        yield count, rows
        for link in links:
            if link not in seen:
                seen.add(link)
                queue.append((project,link))
