"""上海农村产权交易所住宅公示的离线双表交叉核验。原站限制，禁止主动联网。
read_local 接受一个 UTF-8 JSON，见 work/add-reports/contracts.json，字段定义如下。
termsUrl 为原始条件公示网址，terms 为按项目编号索引的
[住宅项目名, 用途, 住宅整套租赁面积, 租期月数, 总价元]，results 为
[编号, 住宅项目名, 成交日, 成交总价万元字符串, 成交公告网址] 组成的数组。
locations 为按项目名索引的 district 和 osm。仅在核实整套住宅时录入条件表。
"""
from datetime import date
from decimal import Decimal
import json
from urllib.parse import urlsplit

from scripts import build
from .report_common import single
from .sources import SourceError


def no_duplicates(pairs):
    result={}
    for key,value in pairs:
        if key in result:
            raise SourceError('公示文件有重复键')
        result[key]=value
    return result


def read_local(path,day,start,scope):
    data=json.loads(path.read_text(encoding='utf-8-sig'),object_pairs_hook=no_duplicates)
    reference = urlsplit(data['termsUrl'])
    if reference.scheme != 'https' or reference.netloc != 'bid360.com.cn':
        raise SourceError('需核实租赁条件来源')
    seen=set()
    rows=[]
    for code, name, when, amount, url in data['results']:
        deal_date=date.fromisoformat(when)
        uri=urlsplit(url)
        if (uri.scheme != 'https' or uri.netloc != 'www.arrbid.com' or
            not uri.path.startswith('/cqjydetail/') or not code or code in seen or url in seen):
            raise SourceError('成交链接不符或编号重复')
        seen.update((code,url))
        project, purpose, area, months, total=data['terms'][code]
        if purpose!='住宅':
            continue
        if (name!=project or type(months)!=int or months <= 0 or type(area) not in (int,float)
                or type(total) not in (int,float) or not area>0 or not total>0
                or not isinstance(amount,str) or Decimal(amount)*10000!=Decimal(str(total))):
            raise SourceError('公示的住宅、期限、面积或总价不一致')
        if not start<=deal_date<=day:
            continue
        loc=data['locations'][name]
        point=single(p for p in build.PLACES[name] if p['osm']==loc['osm'])
        district=build.district(point['lng'],point['lat'])
        if district!=loc['district']:
            raise SourceError('成交项目与位置不符')
        rent=total/months
        row=dict(name=name, date=when, month=when[:7], district=district,
                 source='上海农村产权交易所',kind='市场成交',leaseMode='整租',areaBasis='整套面积',
                 price=round(rent/area,4),area=area,rent=rent,count=1,url=url,termsUrl=data['termsUrl'],
                 locationUrl='https://www.openstreetmap.org/'+loc['osm'],lng=point['lng'],lat=point['lat'],
                 precision='小区',note=f'整套住宅。项目 {code}，租期 {months} 个月，成交总额 {total} 元。',
                 evidence='住宅条件与成交公示按项目编号、住宅名及总价交叉核实。')
        build.validate(row)
        rows.append(row)
    return rows
