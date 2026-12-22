"""上交所仲量联行城投宽庭年末估价报告的原件复核和本地核价摘录回放。

报告扫描版没有文字层，不能靠 OCR 猜读。collect 在线核对已审查的整份原件后，
按本地双重核对过的第 16 页保租房指标回放。报告或摘录有任何变化都停止。
仅核实指定公告，不搜索新公告。read_local 输入原始 PDF，两个入口均需
work/add-reports/jll-rates.json。该摘录限本地研究，不随公开程序分发。
"""
from hashlib import sha256
import json
from scripts import build
from .report_common import point
from .sources import SourceError

BASE = 'https://www.sse.com.cn'
URL = BASE + '/disclosure/fund/announcement/c/new/2026-03-31/508031_20260331_4Y7N.pdf'
EXTRACT = build.ROOT / 'work/add-reports/jll-rates.json'
CHECKSUM = '9b40ccc727cf37c99606e0d34944b3a21abf40a26a8b87ebe724ef8bf9dae259'
NEARBY = 'https://www.gzw.sh.gov.cn/shgzw_zxzx_gqdt/20230331/3f6256bd623b4eaa8ad1250ccf9d6fdb.html'


def extract():
    if not EXTRACT.is_file() or EXTRACT.resolve() != EXTRACT:
        raise SourceError('缺少本地仲量联行租金核价摘录')
    raw=EXTRACT.read_bytes()
    if sha256(raw).hexdigest()!=CHECKSUM:
        raise SourceError('仲量联行核价摘录变化，需重新复核原件')
    return json.loads(raw)


def parse(doc, verified, day, start):
    if not isinstance(doc,bytes) or not doc.startswith(b'%PDF-') or sha256(doc).hexdigest()!=verified['report']:
        raise SourceError('公告与已核实的 PDF 原件不一致，需重新核价')
    common=dict(day=day,start=start,when=verified['date'],district='杨浦区',source='仲量联行',
                url=URL+'#page='+str(verified['page']),
                evidence='估价报告正文第14页，年末含税住宅在租月租金合计除以对应已出租面积。已含优惠，不含物业费及商业用房。')
    a=point(**common,name='城投宽庭-江湾社区',price=verified['rates']['江湾社区'],osm='way/1218194153',
            location='https://www.openstreetmap.org/way/1218194153')
    b=point(**common,name='城投宽庭·光华社区',price=verified['rates']['光华社区'],station='新江湾城',
            location=NEARBY)
    return a+b


def collect(client, day, start, scope, pages):
    verified=extract()
    yield 2,parse(client.get(URL),verified,day,start)


def read_local(path, day, start, scope):
    return parse(path.read_bytes(),extract(),day,start)
