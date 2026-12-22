"""Rental units and denominators. Coverage metadata for the archived source adapters."""
import math

# These entries describe the original extraction rules in the named archives.
# New files are never marked as whole homes on the strength of a platform name alone.
ARCHIVES = {
    ('imports/domestic.json','太平洋房屋'):'整租列表标题与同条人民币月租、面积。',
    ('imports/domestic.json','上海中原地产'):'原始列表标为整租，按同条报价和面积。',
    ('imports/brands.json','房天下'):'整租详情的月租和建筑面积。',
    ('imports/brands.json','上海租房网'):'同一公寓房型的整套直租月租和面积。',
    ('imports/contracts.json','上海农村产权交易所'):'同一住宅租赁标的的公告面积与租期总价。',
    ('imports/district_housing.json','帮租房'):'一室一厅整租转租的面积和月租。',
    ('imports/international.json','Reach Home'):'同一住宅的整套月租与房源面积。',
    ('imports/international.json','Shanghai Rentals'):'同一住宅的整套月租与房源面积。',
    ('market.json','Jason Shanghai Homes'):'同一住宅或独立公寓房型的报价和面积。',
    ('extra_other.json','其他来源'):'同一整套房源帖列出的月租及面积。',
    ('extra_smart.json','SmartShanghai'):'同一套住宅的降价后月租及面积。',
}


def identity(r):
    return tuple(r.get(k) for k in ('source','kind','name','date','area','rent'))


def positive(value):
    return type(value) in (int,float) and math.isfinite(value) and value>0


def unit_price(r, weight):
    """Compute a room quote from original observations. Never divide a room price by the flat."""
    if not positive(weight):
        raise ValueError('厅面积系数须大于零')
    if r.get('areaBasis')=='整套面积' and 'area' in r:
        if 'totalArea' in r and r['area']!=r['totalArea']:
            raise ValueError('整套面积不一致')
        r['totalArea']=r['area']
    if r.get('areaBasis')=='房间面积' and 'area' in r:
        if 'roomArea' in r and r['area']!=r['roomArea']:
            raise ValueError('房间面积不一致')
        r['roomArea']=r['area']
    if not positive(r.get('rent')) or r['count']!=1:
        raise ValueError('单间必须提供明确的单间月租，每条只记一间')
    if 'roomArea' in r:
        area=r['roomArea']
        if not positive(area) or ('totalArea' in r and (not positive(r['totalArea']) or area>=r['totalArea'])):
            raise ValueError('合租房间面积应为正，且小于已知整套面积')
        r.pop('hallWeight',None)
        r['areaBasis']='房间面积'
    else:
        bedrooms,halls=r.get('bedrooms'),r.get('halls')
        if not positive(r.get('totalArea')) or type(bedrooms)!=int or bedrooms<1 or type(halls)!=int or halls<0:
            raise ValueError('合租须提供房间面积，或提供整套面积及明确的室、厅数')
        if bedrooms==1 and halls==0:
            raise ValueError('一室零厅无法按室厅分摊，须给出实际出租部分面积')
        area=r['totalArea']/(bedrooms+weight*halls)
        r.update(areaBasis='户型估算',hallWeight=weight)
    r.update(area=area,price=round(r['rent']/area,4))


def prepare(r, archive, reviews, weight):
    """Attach one explicit basis before checking unit-price range and aggregating."""
    review=reviews.get(identity(r))
    if review:
        if review['leaseMode']=='非住宅':
            return False
        r.update({k:v for k,v in review.items() if k not in ('name','rent','date','source','kind','area')})
        r['totalArea']=review['area']
        r['note']='成交按签约日归月。' if r['kind']=='市场成交' else '挂牌按更新日归月。'
    if 'leaseMode' not in r:
        if 'areaBasis' in r or 'roomArea' in r or 'totalArea' in r:
            raise ValueError('指定计价面积时需明确租赁方式')
        if 'rent' not in r and 'area' not in r:
            r.update(leaseMode='项目',areaBasis='项目公示',evidence='按来源披露的项目单价或分套汇总。')
        elif (archive,r['source']) in ARCHIVES:
            r.update(leaseMode='整租',areaBasis='整套面积',evidence=ARCHIVES[archive,r['source']])
        else:
            r.update(leaseMode='未注明',areaBasis='平台面积',evidence='原资料未区分租赁方式，保留平台原始面积，无法确认出租范围。')
    if r['leaseMode']=='合租':
        unit_price(r,weight)
    elif r['leaseMode']=='整租':
        if 'roomArea' in r or r.get('areaBasis')!='整套面积':
            raise ValueError('整租须与整套面积对应，不能用合租房间面积')
    elif r['leaseMode']=='项目':
        if r.get('areaBasis')!='项目公示' or 'roomArea' in r:
            raise ValueError('项目单价口径不匹配')
    elif r['leaseMode']!='未注明' or r.get('areaBasis')!='平台面积':
        raise ValueError('租赁方式与计价面积口径不一致')
    if r['leaseMode']!='合租' and ('roomArea' in r or 'totalArea' in r):
        raise ValueError('请明确合租房间的计价面积')
    if not isinstance(r.get('evidence'),str) or not r['evidence'].strip():
        raise ValueError('缺少租金与面积对应依据')
    return True
