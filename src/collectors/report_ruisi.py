"""睿思机构披露回核。read_local 接受原文 UTF-8 HTML 或纯文本，仅取月末住宅租金。"""
import re
from .report_common import point, require, single, visible

BASE = 'https://cj.sina.com.cn'
URL = BASE + '/articles/view/7840890301/1d35a7dbd00101ijnk'


def parse(doc, day, start):
    text = visible(doc)
    require(text, '睿思机构', '上实12亿保租房REIT被问询', '城开·阡集汇社区',
            '徐汇区龙川北路777弄', '保租房1006套')
    value = single(re.findall(r'租金单价。2026年3月末有效租金(\d+\.\d+)元/平方米/月，预测首年', text))
    return point(day, start, '2026-03-31', name='城开·阡集汇社区', district='徐汇区',
                 source='睿思机构', url=URL, station='上海南站',
                 location='https://www.umihome.com/apartment/umihome/325520',
                 evidence='3 月末住宅有效租金单价。预测值和商业租金均不计入。', price=float(value))


def collect(client, day, start, scope, pages):
    yield 1, parse(client.get(URL), day, start)


def read_local(path, day, start, scope):
    return parse(path.read_text(encoding='utf-8-sig'), day, start)
