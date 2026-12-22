"""上海市住房租赁公共服务平台公开按间挂牌。

本地回放使用一个 JSON 数组，每项为一次公开查询去掉联系人等无关字段后
的 {date: 上海采集日, page: 页码, total: 总页数, items: 房源列表}。
只保留 PUBLIC_FIELDS 与 flattypename，不读取或保存联系人。平台房型只
表示居室数。按间租金和面积来自同一个独立的房间编号，不按居室数再分摊。
"""
from datetime import date
import json
from math import isfinite
import re
from urllib.parse import urlencode

from scripts import build
from .sources import GOV, GOV_API, GOV_INDEX, PUBLIC_FIELDS, SourceError, eligible, gov_form

BASE = GOV
SOURCE = '上海市住房租赁公共服务平台'
BEDROOMS = {'二居室': 2, '三居室': 3, '四居室': 4, '五居室': 5}
# Conservative review limit for this feed. Do not convert larger entries into
# guessed room sizes: the list has no hall count or separate full-flat area.
MAX_ROOM_AREA = 30


def room_rows(items, observed, scope):
    if not isinstance(items, list) or not items:
        raise SourceError('按间查询结果为空或结构变化')
    result = []
    for raw in items:
        if raw['renttypename'] != '按间':
            raise SourceError('按间查询返回其他租赁方式，暂停该来源')
        if not (isinstance(raw['houseid'], str) and raw['houseid'].isdecimal() and
                isinstance(raw['roomid'], str) and re.fullmatch(r'[a-f0-9]{32}|[0-9]{19}', raw['roomid']) and
                raw['houseid'] != raw['roomid'] and raw['flag'] == 0):
            continue
        bedrooms = BEDROOMS.get(raw['flattypename'])
        if not bedrooms or not raw['communityname']:
            continue
        if not all(isinstance(raw[k], str) and re.fullmatch(r'\d+(?:\.\d+)?', raw[k])
                   for k in ('area', 'price')):
            continue
        area, rent = float(raw['area']), float(raw['price'])
        if not (0 < area <= MAX_ROOM_AREA and area >= scope['minArea'] and isfinite(rent) and rent > 0):
            continue
        name, district = raw['communityname'], raw['regionname']
        points = [p for p in build.PLACES.get(name, ()) if build.district(p['lng'], p['lat']) == district]
        if len(points) != 1:
            continue
        p = points[0]
        query = urlencode({key: raw[key] for key in ('flag', 'houseid', 'roomid')})
        row = dict(
            name=name, district=district, source=SOURCE, kind='市场挂牌',
            leaseMode='合租', areaBasis='房间面积', bedrooms=bedrooms, roomArea=area,
            month=observed.isoformat()[:7], date=observed.isoformat(), count=1,
            area=area, rent=rent, price=round(rent/area, 4),
            lng=p['lng'], lat=p['lat'], precision='小区',
            url=BASE+'/information/housePropertyInfo.html?'+query,
            locationUrl='https://www.openstreetmap.org/'+p['osm'],
            note='上海本地采集日按间挂牌快照，不回填历史月份。',
            evidence=f"平台标明按间出租，{raw['flattypename']}中同一独立房间编号的面积和月租。")
        if eligible(row, scope):
            result.append(row)
    return result


def read_local(path, day, start, scope):
    result = []
    pages = json.loads(path.read_text(encoding='utf-8-sig'))
    if not isinstance(pages, list) or not pages:
        raise SourceError('按间快照缺少分页数组')
    for page in pages:
        observed = date.fromisoformat(page['date'])
        if observed > day or not (1 <= page['page'] <= page['total']):
            raise SourceError('按间快照日期或分页异常')
        if observed >= start:
            result.extend(room_rows(page['items'], observed, scope))
    return result


def collect(client, day, start, scope, pages):
    client.check(GOV_INDEX)
    # The default order clusters districts by listing ID. Spread a limited
    # page budget across the observed result set, including the first page.
    total = None
    for index in range(pages):
        page = 1 if index == 0 else 1 + index * first_total // min(pages, first_total)
        if total is not None and page > total:
            break
        form = gov_form(page)
        form['renttypename'] = '按间'
        response = client.json(GOV_API, form)
        # The public site's houseInfo.js checks errorCode == 1.
        if str(response['errorCode']) != '1':
            raise SourceError('按间查询未返回成功状态')
        data = response['dataInfo']
        total = int(data['page']['totalPages'])
        if index == 0:
            first_total = total
        if int(data['page']['currentPage']) != page or total < page:
            raise SourceError('按间查询分页变化')
        items = [{k: row[k] for k in PUBLIC_FIELDS+('flattypename',)} for row in data['info']]
        yield len(items), room_rows(items, day, scope)
        if page >= total or index+1 >= first_total:
            break
