"""杨浦区政府已核实的一居室保租房公告。read_local 接受该公告的 UTF-8 HTML 或纯文本。"""
import re
from .report_common import point, require, require_whole, single, visible

BASE = 'https://www.shyp.gov.cn'
URL = BASE + '/shypq/ggfw-bmgg/20260901/512613.html'
NAME = '金地草莓社区杨浦滨江店'
DATE = '2026-09-01'


def parse(doc, day, start):
    text = visible(doc)
    require_whole(text)
    require(text, DATE, '来源：上海杨浦', NAME, '杨浦临青路256弄', '官方直租', '保租房')
    # Two fixed point quotes flank a third layout given only as a range. Do not
    # infer its midpoint, and never pair an amount with a different layout.
    pairs = single(re.findall(
        r'租金方面，(\d+)平方米一居室约(\d+)元/月，'
        r'\d+平方米一居室约\d+至\d+元/月，'
        r'(\d+)平方米一居室约(\d+)元/月。', text))
    a, r, b, s = map(int, pairs)
    return point(day, start, DATE, name=NAME, district='杨浦区', source='上海市杨浦区人民政府',
                 url=URL, station='宁国路', location='https://sh.58.com/zufang/89562224807261x.shtml',
                 evidence='上市公告一居室整套建筑面积与对应月租，不计区间报价。',
                 quotes=((a, r), (b, s)))


def collect(client, day, start, scope, pages):
    yield 1, parse(client.get(URL), day, start)


def read_local(path, day, start, scope):
    return parse(path.read_text(encoding='utf-8-sig'), day, start)
