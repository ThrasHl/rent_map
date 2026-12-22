"""UnlockShanghai's historical apartment quotes, retaining availability context."""
from datetime import date
import re
from lxml import html

from scripts import build
from .sources import SourceError

BASE = 'https://www.unlockshanghai.com'
INDEX = BASE+'/property-type/apartment/'
SOURCE = 'UnlockShanghai'
MONTHS = ('January','February','March','April','May','June',
          'July','August','September','October','November','December')

# Local OSM labels plus exact spellings used by this site.
STATIONS = {(k if k.endswith(" Station") else k + " Station"): v for k, v in build.read("station_names.json").items()}
STATIONS.update({'Bei Cai Station': '北蔡',
 'Cao Bao Lu Station': '漕宝路',
 'Chang Ping Lu Station': '昌平路',
 'Chen Xiang Gong Lu Station': '陈翔公路',
 'Da Hua San Lu Station': '大华三路',
 'Dian Shan Hu Da Dao Station': '淀山湖大道',
 'Fang Dian Lu Station': '芳甸路',
 'Gui Lin Lu Station': '桂林路',
 'Hai Lun Lu Station': '海伦路',
 'He Chuan Lu Station': '合川路',
 'Heng Shan Lu Station': '衡山路',
 'Hong Bao Shi Lu Station': '红宝石路',
 'Hongqiao Railway Station': '虹桥火车站',
 'Jiang Ning Lu Station': '江宁路',
 'Jiaotong University Station': '交通大学',
 'Lan Cun Lu Station': '蓝村路',
 'Lan Tian Lu Station': '蓝天路',
 'Long De Lu Station': '隆德路',
 'Long Xi Lu Station': '龙溪路',
 'Lu Ban Lu Station': '鲁班路',
 'Lu Jia Bang Lu Station': '陆家浜路',
 'Nan Xiang Station': '南翔',
 'Pudong South Road Station': '浦东南路',
 'Qu Fu Lu Station': '曲阜路',
 'Shang Cheng Lu Station': '商城路',
 'Shanghai Railway Station': '上海火车站',
 'Shanghai Songjiang Railway Station': '上海松江站',
 'Shanghai South Railway Station': '上海南站',
 'Shanghai West Railway Station': '上海西站',
 'Shui Cheng Lu Station': '水城路',
 'South Huangpi Road Station': '一大会址·黄陂南路',
 'Tang Qiao Station': '塘桥',
 'Wei Ning Lu Station': '威宁路',
 'Wu Ding Lu Station': '武定路',
 'Wu Ning Lu Station': '武宁路',
 'Xiao Nan Men Station': '小南门',
 'Xin Cun Lu Station': '新村路',
 'Xing Zhong Lu Station': '星中路',
 'Xu Ying Lu Station': '徐盈路',
 'Yan An Xi Lu Station': '延安西路',
 'Yang Si Station': '杨思',
 'Yao Hong Lu Station': '姚虹路',
 'Ying Chun Lu Station': '迎春路',
 'You Dian Xin Cun Station': '邮电新村',
 'Yu Qiao Station': '御桥',
 'Zhao Jia Bang Lu Station': '肇嘉浜路',
 'Zhen Ru Station': '真如',
 'Zhong Shan Bei Lu Station': '中山北路',
 'Zhong Tan Lu Station': '中潭路',
 'Zhuan Qiao Station': '颛桥'})

def unique(node,path):
    values={' '.join(el.text_content().split()) for el in node.xpath(path)}
    return values.pop() if len(values)==1 else ''


def read_card(node,day,start,scope,url):
    # Earlier cards in Shanghai Apartments for Rent do not repeat the category badge.
    # Require apartment type and both displayed monthly amounts even on those cards.
    badges=node.xpath('.//a[starts-with(@class,"label-status ")]')
    if (unique(node,'.//li[starts-with(@class,"h-type ")]')!='Apartment'
            or len(node.xpath('.//li[@class="item-price"]'))!=2
            or any(el.text_content().strip()!='For Rent' for el in badges)):
        return None
    title=unique(node,'.//h2/a')
    if not title or re.search(r'\b(?:shared|sharing|roommate|roommates|private room|single room|'
                              r'per room|room for rent|master bedroom|office|for sale|bed space|co-living|coliving)\b'
                              r'|合租|分租|次卧|单间|主卧|床位',title,re.I):
        return None
    addr=unique(node,'.//address')
    if 'Shanghai' not in addr or any(tag in addr for tag in (
           'Lingang','临港','Songjiang','Qingpu','Fengxian','Chongming','Jinshan','Jiading')):
        return None
    links=node.xpath('.//h2/a/@href')
    code=node.get('data-hz-id','')
    if (len(links)!=1 or not re.fullmatch(r'\d+',code)
            or not links[0].startswith(BASE+'/property/') or not links[0].endswith('-'+code+'/')):
        return None
    cost=re.fullmatch(r'¥([0-9]{1,3}(?:,[0-9]{3})*)/mo\.',unique(node,'.//li[@class="item-price"]'))
    size=re.fullmatch(r'(\d+(?:\.\d+)?) sq\.m\.',unique(node,'.//li[starts-with(@class,"h-area ")]'))
    beds=re.fullmatch(r'Beds?: ([1-9])',unique(node,'.//li[starts-with(@class,"h-beds ")]'))
    near=re.fullmatch(r'(.+ Station) · ([0-9]+) min walk',unique(node,'.//span[@class="us-nearby-chip"]'))
    when=re.fullmatch(r'Seen on source ([A-Za-z]+) ([0-9]+), ([0-9]{4})',
                      unique(node,'.//span[@class="us-freshness-meta"]'))
    if not all((cost,size,beds,near,when)) or when[1] not in MONTHS or int(near[2])>18:
        return None
    rent,area,rooms=int(cost[1].replace(',','')),float(size[1]),int(beds[1])
    text_beds=re.search(r'\b(\d+)-Bedroom\b',title,re.I)
    if text_beds and int(text_beds[1])!=rooms:
        return None
    low,high=scope['priceRange']
    if (area<max(scope['minArea'],rooms*8) or (rooms==1 and area>=100) or
            not low<=rent/area<=high):
        return None
    observed=date(int(when[3]),MONTHS.index(when[1])+1,int(when[2]))
    if not start<=observed<=day:
        return None
    station=STATIONS.get(near[1])
    if station not in build.STATIONS:
        return None
    p=build.STATIONS[station]
    district=build.district(p['lng'],p['lat'])
    if not district or district in scope['exclude']:
        return None
    if scope['excludeLingang'] and district=='浦东新区' and build.south_of_river(p['lng'],p['lat']):
        return None
    stamp=observed.isoformat()
    avail=unique(node,'.//span[@class="us-freshness-label"]')
    if avail not in ('Likely unavailable','Needs confirmation','Recently checked'):
        return None
    row=dict(source=SOURCE,kind='市场挂牌',name=title,url=links[0],listUrl=url,
             month=stamp[:7],date=stamp,count=1,leaseMode='整租',areaBasis='整套面积',
             rent=rent,area=area,price=round(rent/area,4),bedrooms=rooms,
             station=station,district=district,
             evidence='上海公寓出租列表 Apartment，同卡两处整套月租 ¥/mo. 一致，并核对室数和总面积 sq.m.。',
             note=f'历史报价按平台最后见于源站日期统计，不能视为当前可租。页面状态 {avail}。'
                  f'距{station}站步行约 {near[2]} 分钟，站点近似定位。')
    build.validate(row)
    return row


def parse(text,day,start,scope,url,seen):
    doc=html.fromstring(text)
    cards=doc.xpath('//*[@data-hz-id][contains(@class,"item-listing-wrap")]')
    if not cards or not doc.xpath('//*[@class="us-freshness-label"]'):
        raise SourceError('UnlockShanghai 缺少挂牌或状态标记')
    rows=[]
    for node in cards:
        row=read_card(node,day,start,scope,url)
        if row is None:
            continue
        key=(row['station'],row['rent'],row['area'],row['bedrooms'],row['month'])
        if row['url'] in seen or key in seen:
            continue
        seen.update([row['url'],key])
        rows.append(row)
    nxt=doc.xpath('//link[@rel="next"]/@href')
    if nxt and (len(nxt)!=1 or not nxt[0].startswith(INDEX+'page/')
                or not re.fullmatch(r'\d+/',nxt[0][len(INDEX+'page/'):])):
        raise SourceError('UnlockShanghai 翻页结构变化')
    return len(cards),rows,nxt[0] if nxt else None


def collect(client,day,start,scope,pages):
    url=INDEX
    seen=set()
    for _ in range(pages):
        if not url:
            break
        if url in seen:
            raise SourceError('UnlockShanghai 翻页循环')
        seen.add(url)
        count,rows,url=parse(client.get(url),day,start,scope,url,seen)
        yield count,rows
