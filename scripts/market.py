"""Jason Shanghai Homes 公开地图，按房源数据最后更新日记录报价。
python scripts/market.py --refresh 重新请求 robots.txt、地图页和公开清单。
python scripts/market.py 读取缓存重建，默认不发起网络请求。
"""
import argparse
import collections
from datetime import date, timedelta
from html.parser import HTMLParser
import json
from pathlib import Path
import time
from urllib.parse import urljoin, urlsplit
from urllib.request import Request, urlopen
from urllib.robotparser import RobotFileParser

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / 'work' / 'market'
BASE = 'https://jasonshanghaihomes.com'
MAP = BASE + '/map-search/'
USER_AGENT = 'ShanghaiRentResearch/1.0'
DISTRICTS = {
    '浦东': '浦东新区', '黄浦': '黄浦区', '长宁': '长宁区', '静安': '静安区',
    '徐汇': '徐汇区', '闵行': '闵行区', '杨浦': '杨浦区', '普陀': '普陀区',
    '虹口': '虹口区', '宝山': '宝山区', '崇明': '崇明区',
    '松江': '松江区', '青浦': '青浦区', '嘉定': '嘉定区', '金山': '金山区', '奉贤': '奉贤区',
}
EXCLUDED = {'松江', '青浦', '嘉定', '金山', '奉贤', '崇明'}
PRECISION = {'compound_verified': '小区', 'street_or_lane_verified': '街道或弄堂，点位近似'}


class MapParser(HTMLParser):
    inventory = None

    def handle_starttag(self, tag, attrs):
        if tag == 'body':
            self.inventory = dict(attrs)['data-inventory']


def read_public(url):
    if urlsplit(url).netloc != urlsplit(BASE).netloc or urlsplit(url).scheme != 'https':
        raise ValueError('仅允许本站 HTTPS 地址')
    req = Request(url, headers={'User-Agent': USER_AGENT})
    with urlopen(req, timeout=30) as r:
        if r.geturl() != url:
            raise ValueError('请求发生跳转，请检查公开页面')
        return r.read().decode('utf-8')


def refresh():
    robots = RobotFileParser()
    robots.parse(read_public(BASE + '/robots.txt').splitlines())

    def get(url):
        if not robots.can_fetch(USER_AGENT, url):
            raise PermissionError(url)
        time.sleep(max(1, robots.crawl_delay(USER_AGENT) or 0))
        return read_public(url)

    parser = MapParser()
    parser.feed(get(MAP))
    if not parser.inventory:
        raise ValueError('地图页无公开房源清单')
    raw = get(urljoin(MAP, parser.inventory))
    parsed = json.loads(raw)
    if not parsed['listings']:
        raise ValueError('清单为空')
    CACHE.mkdir(parents=True, exist_ok=True)
    (CACHE / 'inventory.json').write_text(raw, encoding='utf-8')
    (CACHE / 'inventory.url').write_text(parser.inventory, encoding='utf-8')


def convert(snapshot, start, end, districts, include_lingang=False):
    # 地图脚本 roomFacts([beds, price, area, ...])，普通整租和集中式公寓
    # 每一组房型是一个报价，服务式公寓有租期和价格区间，不能混用。
    seen = set()
    for item in sorted(snapshot['listings'], key=lambda row: row['updated'], reverse=True):
        if item['type'] not in ('property', 'studio') or not item['updated']:
            continue
        day = date.fromisoformat(item['updated'])
        if not start <= day <= end or item['districtZh'] not in districts:
            continue
        if not item['point'] or item['precision'] not in PRECISION:
            continue
        # 地图按 GeoJSON Point 放入 OpenMapTiles 底图，坐标顺序是经纬度。
        lng, lat = item['point']
        if not (120 < lng < 123 and 30 < lat < 32):
            continue
        raw_name = item['streetZh']
        district = DISTRICTS[item['districtZh']]
        if not raw_name or (not include_lingang and ('临港' in raw_name or '临港' in item['titleZh'])):
            continue
        name = raw_name.removeprefix('上海市')
        for prefix in (district, item['districtZh'] + '区', item['districtZh']):
            if name.startswith(prefix):
                name = name.removeprefix(prefix)
                break
        url = urljoin(BASE, item['urlZh'])
        if not name or not url.startswith(BASE + '/zh/'):
            continue
        for beds, rent, area in item['rooms']:
            if not rent or not area or rent <= 0 or area <= 0:
                continue
            key = (lng, lat, item['titleZh'], beds, rent, area)
            if key in seen:
                continue
            seen.add(key)
            kind = '集中式公寓房型' if item['type'] == 'studio' else '整租'
            note = f'{kind}挂牌更新日，{rent:g} 元/月 ÷ {area:g} ㎡。{PRECISION[item["precision"]]}。'
            if item['stale']:
                note += '源站提示需确认可租状态。'
            yield dict(month=day.isoformat()[:7], date=day.isoformat(), name=name,
                       district=district, source='Jason Shanghai Homes', url=url,
                       price=round(rent / area, 4), count=1, kind='市场租赁',
                       lng=lng, lat=lat, note=note, rent=rent, area=area)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--refresh', action='store_true')
    p.add_argument('--start', type=date.fromisoformat, default=date(2025, 12, 18))
    p.add_argument('--end', type=date.fromisoformat, default=date.today() - timedelta(days=1))
    p.add_argument('--include', action='append', choices=sorted(EXCLUDED | {"临港"}), default=[])
    p.add_argument('--out', type=Path, default=ROOT / 'data' / 'market.json')
    args = p.parse_args()
    if args.refresh:
        refresh()
    snap = json.loads((CACHE / 'inventory.json').read_text(encoding='utf-8'))
    rows = list(convert(snap, args.start, args.end, set(DISTRICTS) - EXCLUDED | set(args.include), "临港" in args.include))
    if not rows:
        raise ValueError('区间内无可用数据，不覆盖已有文件')
    args.out.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding='utf-8')
    print(snap['date'], len(rows), len(set((x['lng'], x['lat']) for x in rows)))
    print(collections.Counter(row['month'] for row in rows))
    print(collections.Counter(row['district'] for row in rows))
