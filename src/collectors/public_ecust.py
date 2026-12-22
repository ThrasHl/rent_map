"""One annual public-housing price observation per dated ECUST notice.

read_local accepts a UTF-8 JSON array with fields "url" and "html" per original
page. The article's official project average is used once and is subject to
cross-source public housing deduplication. Appendix units are not new listings.
"""
from datetime import date
import json
import re
from urllib.parse import urljoin

from .bureau import PROJECTS, location
from .sources import SourceError

BASE = 'https://hq.ecust.edu.cn'
INDEX = BASE + '/4602/list.htm'
TITLE = '关于调整上海晶城晶华坊公共租赁住房租赁价格的通知'
NAME = '上海晶城晶华坊'
SOURCE = '华东理工大学后勤保障处'


def parse_notice(url,body,day):
    from lxml import html
    if not url.startswith(BASE+'/'):
        raise SourceError('公租房公告来源发生变化')
    page = html.fromstring(body)
    if [s.strip() for s in page.xpath('//title/text()')] != [TITLE]:
        raise SourceError('公租房定价公告标题变化')
    dates = page.xpath('//td[contains(text(),"发布时间")]')
    articles = page.xpath('//td[@class="article"]')
    if len(dates)!=1 or len(articles)!=1:
        raise SourceError('公租房定价公告缺少原文或日期')
    stamp = re.search(r'发布时间：(\d{4}-\d\d-\d\d)',''.join(dates[0].text_content().split()))
    if not stamp:
        raise SourceError('公租房定价公告发布日期变化')
    published = date.fromisoformat(stamp[1])
    if published>day:
        raise SourceError('公租房定价公告日期晚于采集日')
    article = articles[0]
    text = ''.join(article.text_content().split())
    year=published.year
    prices = re.findall(rf'确定{year}年度租赁价格，即晶华坊{year}年公共租赁住房租金均价为每月每平方米(\d+(?:\.\d+)?)元。',text)
    if not text.startswith('上海市公积金管理中心') or NAME not in text or len(prices)!=1 or float(prices[0])<=0:
        raise SourceError('公租房定价公告缺少同年度的明确项目月均价')
    links=[urljoin(url,a.get('href')) for a in article.xpath('.//a[@href]')
           if a.text_content().strip()==f'{year}上海晶城晶华坊公租房房屋清单及租金标准.pdf']
    if len(links)!=1 or not links[0].startswith(BASE+'/') or not links[0].endswith('.pdf'):
        raise SourceError('公租房定价标准附件变化')
    _,_,district,anchor,reference = PROJECTS[NAME]
    return dict(month=stamp[1][:7],date=stamp[1],name=NAME,district=district,source=SOURCE,
                url=url,evidenceUrl=links[0],kind='公租房',leaseMode='项目',areaBasis='项目公示',
                price=float(prices[0]),count=1,**location(district,anchor,reference),
                evidence='上海市公积金管理中心公布的每月每平方米公租房租金均价，项目计一份。',
                note=f'{year} 年度公租房定价公告，按公告日期记录一次。附件不代表当月可供或成交套数。')


def read_local(path,day,start,scope):
    rows=[]
    for rec in json.loads(path.read_text(encoding='utf-8-sig')):
        row=parse_notice(rec['url'],rec['html'],day)
        if start<=date.fromisoformat(row['date']):
            rows.append(row)
    return rows


def collect(client,day,start,scope,pages):
    from lxml import html
    index=INDEX
    seen=set()
    for _ in range(pages):
        if not index.startswith(BASE+'/4602/') or index in seen:
            raise SourceError('后勤公告翻页地址异常')
        seen.add(index)
        tree=html.fromstring(client.get(index))
        if [v.strip() for v in tree.xpath('//title/text()')] != ['后勤公告']:
            raise SourceError('后勤公告列表标题变化')
        notices = [urljoin(index,a.get('href')) for a in tree.xpath('//a[@href]')
                   if a.get('title')==TITLE and a.text_content().strip()==TITLE]
        result=[]
        for url in notices:
            if not url.startswith(BASE+'/') or url in seen:
                raise SourceError('公租房定价公告链接重复或来源不符')
            seen.add(url)
            row=parse_notice(url,client.get(url),day)
            if start<=date.fromisoformat(row['date']):
                result.append(row)
        yield len(notices),result
        next_links=[a.get('href') for a in tree.xpath('//a[@href]') if a.text_content().strip()=='下一页>>']
        if not next_links:
            break
        index=urljoin(index,next_links[0])
