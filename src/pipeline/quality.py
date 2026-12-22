"""Auditable flags, coverage tables, and conservative cross-source comparisons."""
from collections import Counter, defaultdict
from datetime import date
from statistics import quantiles


def months(scope):
    y, m = map(int, scope['start'][:7].split('-'))
    while f'{y:04}-{m:02}' <= scope['end'][:7]:
        yield f'{y:04}-{m:02}'
        y, m = (y+1, 1) if m == 12 else (y, m+1)


def similar_pairs(rows):
    """For inspection only. No price is averaged or removed by this detector."""
    groups = defaultdict(list)
    for number, r in enumerate(rows, 1):
        if (r['kind'] == '市场挂牌' and r['precision'] == '小区' and
                'date' in r and 'rent' in r and r['count'] == 1):
            key = (r['district'], r['name'], r['leaseMode'], r['areaBasis'])
            groups[key].append((date.fromisoformat(r['date']).toordinal(), number, r))
    for group in groups.values():
        group.sort()
        for i, (day, number, row) in enumerate(group):
            for j in range(i+1, len(group)):
                later, other, right = group[j]
                if later-day > 7:
                    break
                if right['source'] == row['source']:
                    continue
                if any(row[k] != right[k] for k in ('bedrooms', 'halls', 'floor')
                       if k in row and k in right):
                    continue
                if abs(row['area']-right['area']) > min(row['area'], right['area'])*.01:
                    continue
                if abs(row['rent']-right['rent']) > min(row['rent'], right['rent'])*.03:
                    continue
                if row.get('jointQuote') and row['jointQuote'] == right.get('jointQuote'):
                    continue
                if ((row['lng']-right['lng'])*95.2)**2 + ((row['lat']-right['lat'])*111.2)**2 > .2**2:
                    continue
                yield {'left': number, 'right': other, 'dateGap': later-day,
                       'name': row['name'], 'sources': [row['source'], right['source']],
                       'rent': [row['rent'], right['rent']], 'area': [row['area'], right['area']],
                       'links': [row['url'], right['url']]}


def report(data, log, districts):
    rows, scope = data['rows'], data['scope']
    by_source = defaultdict(Counter)
    by_district = defaultdict(Counter)
    groups = defaultdict(list)
    merged = set()
    n = 0
    for r in rows:
        by_source[r['source']][r['month']] += r['count']
        join = r.get('jointQuote')
        if join and join in merged:
            continue
        if join:
            merged.add(join)
        n += r['count']
        by_district[r['district']][r['month']] += r['count']
        if 'area' in r:
            groups[r['district'], r['kind'], r['leaseMode']].append(r)
    flagged = defaultdict(list)
    names = Counter()
    for group in groups.values():
        if len(group) < 20:
            continue
        for key, label in (('price', '单价异常'), ('area', '面积异常')):
            q1, _, q3 = quantiles((r[key] for r in group), method='inclusive')
            delta = 1.5*(q3-q1)
            if delta > 0:
                for r in group:
                    if not q1-delta <= r[key] <= q3+delta:
                        flagged[id(r)].append(label)
    flags = []
    for i, r in enumerate(rows, 1):
        tags = flagged[id(r)]
        if r['leaseMode'] == '未注明':
            tags.append('方式未注明')
        if r['areaBasis'] == '户型估算':
            tags.append('房间面积估算')
        if r['leaseMode'] == '整租' and any(t in r['note']+' '+r['evidence']
                for t in ('合租', '只租一间', '分租', '仅租一间', '次卧出租', '主卧出租')):
            tags.append('整租标记与描述冲突')
        if r['leaseMode'] == '整租' and r.get('bedrooms') == 1 and r.get('area', 0) >= 100:
            tags.append('大面积一室')
        if tags:
            names.update(tags)
            flags.append({'line': i, 'reasons': tags, 'source': r['source'], 'name': r['name'],
                          'when': r.get('date', r['month']), 'price': r['price'], 'url': r['url']})
    period = list(months(scope))
    def grid(mapping, keys):
        return {s: {m: mapping[s][m] for m in period} for s in sorted(keys)}
    return {
        'scope': scope, 'records': len(rows), 'samples': n,
        'sources': grid(by_source, by_source),
        'districts': grid(by_district, set(districts)-set(scope['exclude'])),
        'positions': len({(r['lng'], r['lat']) for r in rows}),
        'mergeGroups': len(merged), 'buildLog': dict(log),
        'flagCounts': dict(names), 'flags': flags, 'similar': list(similar_pairs(rows))
    }
