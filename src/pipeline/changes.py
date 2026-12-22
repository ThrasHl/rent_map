"""Compare immutable observations without confusing a listing page with a property ID."""
from collections import defaultdict
import json


def key(row):
    return tuple(row.get(k) for k in ('source','kind','url','month','date','name'))


def contents(row):
    # Group numbers are positional. Other values, including the grouping status, matter.
    if 'jointQuote' in row:
        row = dict(row, jointQuote=True)
    return json.dumps(row, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(',', ':'))


def partition(rows):
    result = defaultdict(dict)
    for row in rows:
        result[key(row)][contents(row)] = row
    return result


def compare(before, after, *, details=False):
    old = partition(before)
    new = partition(after)
    totals = {'added': 0, 'removed': 0, 'changed': 0}
    changes = []
    def record(kind, left, right):
        totals[kind] += 1
        if details:
            changes.append({'action':kind, 'before':left, 'after':right})
    for identity in dict.fromkeys([*old, *new]):
        a, b = old[identity], new[identity]
        removed = [v for k, v in a.items() if k not in b]
        added = [v for k, v in b.items() if k not in a]
        if len(removed) == len(added) == 1:
            record('changed', removed[0], added[0])
        else:
            for row in removed:
                record('removed', row, None)
            for row in added:
                record('added', None, row)
    return (totals, changes) if details else totals
