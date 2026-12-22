"""Public listings only. Never infer a publication date or fill a missing unit size."""
from datetime import date
from math import isfinite
from urllib.parse import urlencode

from scripts import build, market

GOV = 'https://zfzl.fgj.sh.gov.cn'
GOV_INDEX = GOV + '/information/allHouseInfo.html'
GOV_API = GOV + '/HouseInfo/getNewHouseInfo'
ROOTS = {'gov': GOV, 'market': market.BASE}
PUBLIC_FIELDS = ('communityname', 'renttypename', 'regionname', 'price', 'area',
                 'houseid', 'roomid', 'flag')
INVENTORY_FIELDS = ('type', 'titleZh', 'districtZh', 'streetZh', 'urlZh', 'rooms',
                    'point', 'precision', 'stale', 'updated')


class SourceError(RuntimeError):
    """A public source did not meet the expected response contract."""


def gov_form(page):
    # Corresponds to the public whole-unit search in scripts/gov_snapshot.py.
    return dict(pageno=page, order=1, asc=1, communityname='', regionname='',
                houseresourcetype='', projectArea='', flattype='', priceleast='',
                pricemax='', renttypename='整租', fitment='', arealeast='', areamax='')


def gov_page(payload, index):
    if str(payload['errorCode']) != '1':
        raise SourceError('公共服务平台未返回成功状态')
    data = payload['dataInfo']
    pages = int(data['page']['totalPages'])
    if int(data['page']['currentPage']) != index or pages < index:
        raise SourceError('公共服务平台分页变化')
    if not isinstance(data['info'], list) or not data['info']:
        raise SourceError('公共服务平台结果为空或结构变化')
    items = [{k: row[k] for k in PUBLIC_FIELDS} for row in data['info']]
    if any(row['renttypename'] != '整租' for row in items):
        raise SourceError('整租查询返回其他租赁方式，暂停该来源')
    return dict(items=items, pages=pages)


def sanitize_market(payload, day):
    if date.fromisoformat(payload['date']) > day:
        raise SourceError('地图清单日期晚于本次采集日')
    if not payload['listings'] or not isinstance(payload['listings'], list):
        raise SourceError('地图清单为空或列表结构变化')
    listings = []
    for item in payload['listings']:
        if item['type'] not in ('property', 'studio'):
            continue
        r = {k: item[k] for k in INVENTORY_FIELDS}
        if not isinstance(r['rooms'], list) or any(
                not isinstance(room,list) or len(room) != 3 for room in r['rooms']):
            raise SourceError('每房型的卧室数、租金与面积格式变化')
        if r['updated'] and date.fromisoformat(r['updated']) > day:
            raise SourceError('挂牌更新日晚于采集日')
        if isinstance(r['stale'], bool) and r['districtZh'] in market.DISTRICTS:
            listings.append(r)
        else:
            raise SourceError('行政区或挂牌状态字段变化')
    if not listings:
        raise SourceError('地图清单缺少独立公寓或整套住宅')
    return dict(date=payload['date'], listings=listings)


def gov_rows(page, day):
    for raw in page['items']:
        if raw['renttypename'] != '整租' or not raw['communityname']:
            continue
        n, d = raw['communityname'], raw['regionname']
        if not raw['houseid']:
            raise SourceError('缺少挂牌标识')
        points = [p for p in build.PLACES.get(n, ()) if build.district(p['lng'],p['lat']) == d]
        if len(points) != 1:
            continue
        p = points[0]
        rent, area = float(raw['price']), float(raw['area'])
        if not (isfinite(rent) and isfinite(area) and rent > 0 and area > 0):
            continue
        query = urlencode({k: raw[k] for k in ('flag', 'houseid', 'roomid')})
        yield dict(
            name=n, district=d, source='上海市住房租赁公共服务平台',
            kind='市场挂牌', leaseMode='整租', areaBasis='整套面积',
            month=day.isoformat()[:7], date=day.isoformat(), count=1,
            area=area, rent=rent, price=round(rent/area,4),
            lng=p['lng'], lat=p['lat'], precision='小区',
            url=GOV+'/information/housePropertyInfo.html?'+query,
            locationUrl='https://www.openstreetmap.org/'+p['osm'],
            note='上海本地采集日公开挂牌快照，不回填历史月份。',
            evidence='公共服务平台同一条整租挂牌披露的人民币月租和整套面积。')


def market_rows(payload, day, start, scope):
    districts = {name for name,d in market.DISTRICTS.items() if d not in scope['exclude']}
    for row in market.convert(payload, start, day, districts, not scope['excludeLingang']):
        row.update(kind='市场挂牌', leaseMode='整租', areaBasis='整套面积',
                   precision='街巷' if market.PRECISION['street_or_lane_verified'] in row['note'] else '小区',
                   evidence='公开地图中同一整套住宅或独立公寓房型的租金和面积，按更新日统计。')
        yield row


def eligible(row, scope):
    build.validate(row)
    point = build.STATIONS[row['station']] if 'station' in row else row
    district = build.district(point['lng'],point['lat'])
    if not district or district in scope['exclude'] or row.get('district') in scope['exclude']:
        return False
    if scope['excludeLingang'] and ('临港' in row['name'] or
            district=='浦东新区' and build.south_of_river(point['lng'], point['lat'])):
        return False
    low, high = scope['priceRange']
    return ('area' not in row or row['area']>=scope['minArea']) and low<=row['price']<=high
