"""Fail CI if local archives or legacy per-listing extracts are tracked."""
from pathlib import Path
from subprocess import check_output

ROOT=Path(__file__).resolve().parents[1]
ALLOWED={
    'config/collect.json','config/scope.json','package.json','package-lock.json',
    'scripts/prepare.py',
    *('scripts/'+n+'.py' for n in ('area_basis','basemap','basemap_districts','basemap_places',
         'build','check_public','collect','demo','market','metro','pipeline','release'))
}


def blocked(paths):
    return sorted(p for p in paths if p not in ALLOWED and
                  (p.startswith(('data/','web/data/','config/','scripts/','node_modules/','work/','.env'))
                   or p.endswith(('.sqlite','.db','.sqlite3','.log','.csv','.zip','.jsonl','.xlsx','.json','.pbf','.pdf','.html.gz','.parquet','.png','.jpg','.webp','.jsonl.gz'))))


def main():
    files=check_output(['git','ls-files','-z'],cwd=ROOT).decode('utf8').split('\0')
    bad=blocked(files)
    if bad:
        raise SystemExit('请检查将被纳入仓库的本地资料\n'+'\n'.join(bad))
    print('Public tree check passed.')


if __name__=='__main__':
    main()
