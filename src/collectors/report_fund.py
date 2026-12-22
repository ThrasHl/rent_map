"""汇添富上海地产租赁住房说明书的月末合同单价复核。
联网调用依赖 PyMuPDF 1.26.7。离线 read_local 支持该版原始 PDF 或按页用换页符
连接的 UTF-8 文字（work/district_housing/jing.txt），文字模式无需第三方包。
"""
from decimal import Decimal
import re
from .report_common import point, require, single
from .sources import SourceError

BASE = 'https://notice.10jqka.com.cn'
URL = BASE + '/api/pdf/cea23689be182348.pdf'
DATES = ('2026-06-30','2025-12-31','2024-12-31','2023-12-31')
PAGES = (1,74,137,213,216)


def from_pdf(payload):
    if not isinstance(payload,bytes) or not payload.startswith(b'%PDF-'):
        raise SourceError('基金说明书没有返回 PDF')
    try:
        import pymupdf
    except ImportError as exc:
        raise SourceError('缺少 PyMuPDF，改用已核验的换页文本离线回放') from exc
    with pymupdf.open(stream=payload,filetype='pdf') as doc:
        if len(doc) <= max(PAGES):
            raise SourceError('基金披露页码变化')
        return {i:doc[i].get_text() for i in PAGES}


def rates(page, heading, footnote, fields):
    normalized = ''.join(page.split())
    require(normalized, heading+'期末合同租金单价及增长率情况单位：元/㎡/天，元/个/月物业类型指标'
            f'2026年6月末{footnote}2025年末2024年末2023年末')
    table = normalized.split(heading,1)[1].split('配套商业租金单价',1)[0]
    require(normalized,'配套商业租金单价')
    for field in fields:
        # Accept only this verified four-column table with two-decimal daily prices.
        values = single(re.findall(re.escape(field+'租金单价')+r'(\d\.\d{2})'*4+'增长率',table))
        yield [Decimal(v)*365/12 for v in values]


def parse(pages, day, start):
    require(''.join(pages[1].split()),'汇添富上海地产租赁住房封闭式基础设施证券投资基金')
    require(''.join(pages[74].split()),'璟博项目紧邻内环高架，距离地铁6号线临沂新村站')
    require(''.join(pages[137].split()),'日租金=（月租金×12）÷365')
    public, market = rates(pages[213], '表2-68璟耀项目','23',('其中：保障性租赁住房','市场化租赁住房'))
    (binjiang,) = rates(pages[216], '表2-70璟博项目','25',('租赁住房',))
    out=[]
    for i,dt in enumerate(DATES):
        if dt > day.isoformat() or dt < start.isoformat():
            continue
        for kind, series in (('保障性租赁住房',public), ('市场化在租合同',market)):
            out.extend(point(day,start,dt,name='城方·耀华璟耀社区',district='浦东新区',source='汇添富基金',
                             url=URL+'#page=214',location='https://www.openstreetmap.org/way/511380669',
                             osm='way/511380669',kind=kind,price=series[i],
                             evidence=f'说明书表2-68，{kind}期末合同日单价按365÷12换算。未计合计栏、商业及车位。'))
        out.extend(point(day,start,dt,name='城方·璟博滨江社区',district='浦东新区',source='汇添富基金',
                         url=URL+'#page=217',location=URL+'#page=75',station='临沂新村',price=binjiang[i],
                         evidence='说明书表2-70，租赁住房期末合同日单价按365÷12换算。未计商业及车位。'))
    return out


def collect(client, day, start, scope, pages):
    yield 1, parse(from_pdf(client.get(URL)),day,start)


def read_local(path, day, start, scope):
    payload=path.read_bytes()
    if payload.startswith(b'%PDF-'):
        pages=from_pdf(payload)
    else:
        text=payload.decode('utf-8-sig').split('\f')
        if len(text) <= max(PAGES):
            raise SourceError('说明书文字缺少原始页标记')
        pages={i:text[i] for i in PAGES}
    return parse(pages,day,start)
