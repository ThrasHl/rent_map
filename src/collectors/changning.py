"""Changning public housing by release day.

read_local accepts extra_changning.json: an array of verified public notices with
name, date (YYYY-MM-DD), url and units as [building area, monthly CNY rent] pairs.
Only the original full-unit price table is eligible. Never store applicant names.
"""
from datetime import date
import json
from math import isfinite
import re
from statistics import fmean
from urllib.parse import urljoin

from .bureau import location
from .sources import SourceError

BASE = 'https://www.shcngz.com'
INDEX = BASE+'/pages/part_info.aspx'
SOURCE = '上海长宁保障性住房有限公司'
TITLE = re.compile(r'(.+?)(\d{4})年(\d+)月(\d+)日开放(?:(\d+)套)?房源')
DETAIL = re.compile(re.escape(BASE) + r'/pages/part_detail\.aspx\?newsid=\d+')
# Exact project locations previously checked against the operator's own project pages.
PROJECTS = {
    '晨和公寓（协和家园）': ('way/1154869554','协和家园'),
    '晨宁公寓（中海宁熙苑）': ('way/1377273938','中海长宁第'),
    '协合花苑': ('way/901514909','协合花苑'),
    '晨怡公寓': ('way/1433201558','天义小区'),
    '华东化工大厦': ('江苏路','https://www.taiwu.com/zufang/TWZ2026102500396-1.html'),
    '晨飞公寓': ('江苏路',BASE+'/pages/house_matching.aspx?houseid=11&st=1'),
}


def project(rec,scope):
    name,stamp,url,units = rec['name'],rec['date'],rec['url'],rec['units']
    if name not in PROJECTS or not DETAIL.fullmatch(url):
        raise SourceError('长宁项目或原文地址未核验')
    if set(rec) != {'name','date','url','units'} or not isinstance(units,list) or not units:
        raise SourceError('长宁公示须为完整的逐套面积和月租摘录')
    prices=[]
    lo,hi=scope['priceRange']
    for pair in units:
        if not isinstance(pair,list) or len(pair)!=2 or any(
                type(n) not in (int,float) or not isfinite(n) or n<=0 for n in pair):
            raise SourceError('长宁公示缺少明确的面积或租金')
        area,rent=pair
        if area<scope['minArea'] or not lo<=rent/area<=hi:
            raise SourceError('长宁公示逐套单价或面积超出核验范围')
        prices.append(rent/area)
    return dict(month=stamp[:7],date=stamp,name=name,district='长宁区',source=SOURCE,
                url=url,price=round(fmean(prices),4),count=len(prices),kind='公租房',
                leaseMode='项目',areaBasis='项目公示',
                evidence='同一套公租房的月租金与建筑面积逐行配对，再将各套单位租金等权平均。',
                note=f'按开放日统计，{len(prices)} 套区筹公租房，实际租金以签约为准。',
                **location('长宁区',*PROJECTS[name]))


def read_local(path,day,start,scope):
    result=[]
    seen=set()
    for rec in json.loads(path.read_text(encoding='utf-8-sig')):
        if not start<=date.fromisoformat(rec['date'])<=day:
            continue
        if rec['url'] in seen:
            raise SourceError('长宁公示链接重复')
        seen.add(rec['url'])
        result.append(project(rec,scope))
    return result


def parse_notice(source,title,url,scope):
    from lxml import html
    tree=html.fromstring(source)
    m=TITLE.fullmatch(title)
    if not m or title not in tree.xpath('//h4/text()'):
        raise SourceError('长宁公示标题与清单不符')
    stamp=date(*(int(m[i]) for i in (2,3,4)))
    for table in tree.xpath('//table'):
        rows=[[''.join(cell.text_content().split()) for cell in tr.xpath('./td|./th')]
              for tr in table.xpath('.//tr')]
        if not rows or rows[0]!=['序号','房号','房型','建筑面积','租金','朝向']:
            continue
        units=[]
        seen=set()
        for i,values in enumerate(rows[1:],1):
            if len(values)!=6 or values[0]!=str(i) or not values[1] or values[1] in seen:
                raise SourceError('长宁公示缺列、重复房号或序号不连贯')
            if not re.fullmatch(r'[一二三四五六七八九十\d]+室(?:[一二三四五六七八九十零\d]+厅)?',values[2]):
                raise SourceError('长宁公示户型无法核实完整出租范围')
            if any(word in ''.join(values) for word in ('合租','床位','按间','单人','每人','分租')):
                raise SourceError('公租房单间或床位租金不能使用整套面积')
            seen.add(values[1])
            units.append([float(values[3]),int(values[4])])
        if m[5] and int(m[5])!=len(units):
            raise SourceError('长宁清单所列房源数与表内套数不一致')
        return project(dict(name=m[1],date=stamp.isoformat(),units=units,url=url),scope)
    raise SourceError('长宁公示缺少逐套租金和建筑面积表')


def collect(client,day,start,scope,pages):
    from lxml import html
    index=INDEX
    visited=set()
    for _ in range(pages):
        if index in visited or not index.startswith(INDEX):
            raise SourceError('长宁清单翻页地址异常')
        visited.add(index)
        tree=html.fromstring(client.get(index))
        entries=tree.xpath('//ul[@class="news_list_ul"]/li')
        if not entries:
            raise SourceError('长宁公示列表结构变化')
        result=[]
        for li in entries:
            title=li.findtext('p','').strip()
            m=TITLE.fullmatch(title)
            if not m or m[1] not in PROJECTS:
                continue
            if not start<=date(*(int(m[i]) for i in (2,3,4)))<=day:
                continue
            url=urljoin(index,li.find('a').attrib['href'])
            if not DETAIL.fullmatch(url) or url in visited:
                raise SourceError('长宁公示重复或详情地址变化')
            visited.add(url)
            result.append(parse_notice(client.get(url),title,url,scope))
        yield len(entries),result
        links=tree.xpath('//a[text()="下一页"]/@href')
        if not links:
            break
        index=urljoin(index,links[0])
