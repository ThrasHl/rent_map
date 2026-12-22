"""新华财经报道在财经头条的署名转载。read_local 接受该篇 UTF-8 HTML 或纯文本。"""
import re
from .report_common import point, require, require_whole, single, visible

BASE = 'https://webapp.feheadline.com'
# Reprint links can contain user-specific parameters. Keep those links local.
ARTICLE = BASE + '/news/10643423/2276024'
ORIGIN = 'https://m.cnfin.com/qy-lb/zixun/20260313/4386059_1.html'


def parse(doc, day, start):
    text = visible(doc)
    require_whole(text)
    require(text, '新华财经上海3月13日电', '2026年春节后', '61万套保租房如何重塑上海住房租赁市场格局')
    # The page repeats its summary in the body. Conflicting quotations are rejected.
    a, r = single(set(re.findall(
        r'闵行的城方社区·江月路店，一套(\d+)平方米的一室户租金打81折后可降至(\d+)元／月，', text)))
    rows = point(day, start, '2026-03-13', name='城方社区·江月路店', district='闵行区',
                 source='新华财经', url=ORIGIN, station='江月路',
                 location='https://www.shdczf.com/dccf/tjsq/minhang/20251111/3cbbd2702731444c8a83f4a2a0975ec3.html',
                 evidence='按原报道日期计一室户整套八一折租金，水电券未折抵。', quotes=((int(a), int(r)),))
    return rows


def collect(client, day, start, scope, pages):
    from scripts import build
    from .sources import SourceError
    from urllib.parse import urlsplit
    path = build.ROOT / 'work' / 'collect' / 'report_cnfin_url.txt'
    if not path.is_file() or path.resolve() != path:
        raise SourceError('请提供有权访问的转载原文链接，或使用本地摘录')
    url = path.read_text(encoding='utf-8-sig').strip()
    parsed = urlsplit(url)
    if parsed.fragment or parsed._replace(query='').geturl() != ARTICLE:
        raise SourceError('转载原文路径与已审核的报道不符')
    yield 1, parse(client.get(url), day, start)


def read_local(path, day, start, scope):
    return parse(path.read_text(encoding='utf-8-sig'), day, start)
