"""中指研究院 2026 年高校毕业季报告。read_local 接受注明来源的 ZAKER 版 HTML 或 UTF-8 纯文本。"""
import re
from .report_common import point, require, require_whole, single, visible

BASE = 'https://applocal.myzaker.com'
URL = BASE + '/news/article.php?pk=6a8a351a8e9f095be13ade4d'


def parse(doc, day, start):
    text = visible(doc)
    require(text, '中指研究院', '08-23', '2026年，全国普通高校毕业生规模预计达1270万人')
    text = single(re.findall(r'典型案例二：上海浦发有家浦馨青年人才社区(.*?)典型案例三：武汉', text))
    require(text, '浦东新区低租金青年公寓', '浦东新区建韵路188弄', '距地铁18号线繁荣路站400米')
    require_whole(text)
    a, r, b, s = map(int, single(re.findall(
        r'(?<![\d.至])(\d+)平房源折后租金约(\d+)元/月；(\d+)平房源折后约(\d+)元/月。', text)))
    return point(day, start, '2026-08-23', name='浦发有家浦馨青年人才社区', district='浦东新区',
                 source='中指研究院', url=URL, station='繁荣路', location=URL,
                 evidence='按报告发布日计入。专项低租金青年公寓优惠价，申请有条件。建韵路188弄，距繁荣路站400米。',
                 quotes=((a, r), (b, s)))


def collect(client, day, start, scope, pages):
    yield 1, parse(client.get(URL), day, start)


def read_local(path, day, start, scope):
    return parse(path.read_text(encoding='utf-8-sig'), day, start)
