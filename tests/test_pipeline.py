"""Regression tests use isolated work directories. No live data is published."""
import unittest

from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from scripts import build, pipeline
from src.pipeline.changes import compare
from src.pipeline import ingest, store
from src.pipeline.quality import report, similar_pairs


def example():
    return dict(name='测试公寓', price=100, area=49, rent=4900, count=1, bedrooms=1, halls=1, leaseMode='整租',
                areaBasis='整套面积', source='模拟渠道', locationUrl='https://example.org/geo',
                district='普陀区', kind='市场挂牌', url='https://example.org/listing/1', evidence='测试',
                date='2026-11-05', month='2026-11', precision='小区', note='测试数据',
                lng=121.432551, lat=31.243518)


class QualityTests(unittest.TestCase):
    def setUp(self):
        self.row = example()

    def test_similarity_and_contradictions(self):
        other = dict(self.row, source='测试渠道', date='2026-11-12', rent=self.row['rent']+1)
        self.assertEqual(len(list(similar_pairs([other, self.row]))), 1)
        for update in ({'date': '2026-11-13'}, {'area': 99}, {'rent': 50000},
                       {'bedrooms': 5}, {'leaseMode': '合租'}, {'floor': 6},
                       {'precision': '站点'}, {'source': self.row['source']}):
            self.assertEqual(list(similar_pairs([dict(self.row, floor=3), dict(other, **update)])), [])
        self.assertFalse(list(similar_pairs([dict(self.row, jointQuote=1), dict(other, jointQuote=1)])))

    def test_coverage_and_flags(self):
        scope = dict(build.read('scope.json'), start='2026-11-01')
        pool = [dict(self.row, price=100+i, area=35+i) for i in range(20)]
        pool.append(dict(self.row, area=200, price=400, note='次卧出租'))
        pool.extend([dict(self.row, source=source, jointQuote=1) for source in ('A','B')])
        result = report({'scope': scope, 'rows': pool}, {}, ['普陀区','黄浦区','崇明区'])
        self.assertEqual((result['records'], result['samples']), (23, 22))
        self.assertEqual(result['sources']['A'], {'2026-11':1, '2026-12':0})
        self.assertEqual(result['districts']['黄浦区']['2026-11'], 0)
        self.assertNotIn('崇明区', result['districts'])
        self.assertIn('单价异常', result['flagCounts'])
        self.assertIn('面积异常', result['flagCounts'])
        self.assertIn('整租标记与描述冲突', result['flagCounts'])




class StorageTests(unittest.TestCase):
    def setUp(self):
        root = build.ROOT / 'work' / 'pipeline'
        root.mkdir(parents=True, exist_ok=True)
        folder = TemporaryDirectory(dir=root)
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        self.target = self.home/'preview'/'rent.js'
        row = example()
        self.first = dict(scope=build.read('scope.json'), river=build.RIVER, rows=[row])
        self.second = dict(self.first, rows=[row, dict(row,name='第二个项目')])

    def test_increment_and_rollback(self):
        raw = b'[]'
        batch = {store.digest(raw):raw}
        with store.catalog(self.home) as db:
            self.assertEqual(store.save(db, self.first, {}, {}, {}), (1, True))
            self.assertEqual(store.save(db, self.second, {}, batch, {}), (2, True))
            self.assertEqual(store.save(db, self.second, {}, batch, {}), (2, False))
            self.assertEqual(store.info(db)['parent'],1)
            self.assertEqual(db.execute('SELECT count(*) FROM records').fetchone()[0],2)
            self.assertEqual(store.read_batches(db),batch)
        with store.catalog(self.home) as db:
            self.assertEqual(store.restore(db,1),self.first)
            self.assertEqual(store.restore(db),self.second)
            store.checkout(db,1)
            self.assertEqual(store.head(db),1)
            self.assertEqual(store.read_batches(db),{})
            self.assertEqual(db.execute('SELECT count(*) FROM current_records').fetchone()[0],1)
        with self.assertRaises(ValueError):
            with store.catalog(self.home) as db:
                store.checkout(db,2)
                store.checkout(db,99)
        with store.catalog(self.home) as db:
            self.assertEqual(store.head(db),1)

    def test_safe_publish_and_recovery(self):
        with store.catalog(self.home) as db:
            for data in (self.first,self.second):
                store.save(db,data,{},{},{})
            out = self.target
            self.assertTrue(store.publish(db,2,self.home,out))
            self.assertFalse(store.publish(db,2,self.home,out))
            out.write_bytes(out.read_bytes().replace(b'\n', b'\r\n'))
            self.assertTrue(pipeline.history(db,out)['versions'][0]['matchesMap'])
            self.assertFalse(store.publish(db,2,self.home,out))
            newer = out.read_bytes()
            self.assertTrue(store.publish(db,1,self.home,out))
            self.assertEqual((self.home/'backups'/(store.digest(newer)+'.js')).read_bytes(),newer)
            self.assertEqual(out.read_bytes(),store.snapshot_bytes(self.first))
            with patch('src.pipeline.store.os.replace',side_effect=OSError('busy')):
                with self.assertRaises(OSError):
                    store.publish(db,2,self.home,out)
            self.assertEqual(out.read_bytes(),store.snapshot_bytes(self.first))
            self.assertEqual(list(self.home.rglob('*.tmp')),[])
            db.execute('DELETE FROM entries WHERE version=2')
            with self.assertRaisesRegex(ValueError,'完整性'):
                store.publish(db,2,self.home,out)
            self.assertEqual(out.read_bytes(),store.snapshot_bytes(self.first))




class IngestionTests(unittest.TestCase):
    def setUp(self):
        root = build.ROOT / 'work' / 'pipeline'
        root.mkdir(parents=True, exist_ok=True)
        workspace = TemporaryDirectory(dir=root)
        self.addCleanup(workspace.cleanup)
        self.home = Path(workspace.name)
        self.inbox = self.home / 'inbox'
        self.inbox.mkdir()
        self.row = dict(example(),name='测试项目甲',source='管线测试')
        self.file = self.inbox / 'period.json'
        self.options = SimpleNamespace(start=self.row['date'], end=self.row['date'], inbox=self.inbox,
            reset_scope=False, replace_inbox=False, forget=[], include=[], exclude=[], archives=True)

    def test_difference(self):
        a = self.row
        b = dict(a, price=343)
        c = dict(a, price=332)
        self.assertEqual(compare([a],[b]),dict(added=0,removed=0,changed=1))
        self.assertEqual(compare([a],[b,c]),dict(added=2,removed=1,changed=0))
        self.assertEqual(compare([b],[a,c],details=True)[1][0]['action'],'removed')
        self.assertEqual(compare([dict(a,jointQuote=1)],[dict(a,jointQuote=2)])['changed'],0)

    def test_invalid_and_empty_inbox(self):
        with store.catalog(self.home) as db:
            for text in ('[]','{}','[{"id":1,"id":2}]','[{','[0]', '[{"area":true}]', '[{"price":NaN}]'):
                self.file.write_text(text, encoding='utf8')
                with self.assertRaises(ValueError):
                    ingest.import_files(db,self.inbox)
            with self.assertRaises(ValueError):
                ingest.import_files(db,replace=True)

    @unittest.skipUnless((build.DATA/'gov.json').is_file(), '需要私有原始数据进行全量构建')
    def test_incremental_build(self):
        self.file.write_text(build.encode([self.row,self.row]), encoding='utf8')
        with store.catalog(self.home) as db:
            first,created,_=ingest.rebuild(db,self.home,self.options)
            self.assertTrue(created)
            self.assertEqual(sum(r['source']=='管线测试' for r in store.restore(db)['rows']),1)
            self.file.write_text(build.encode([self.row]),encoding='utf8')
            self.assertEqual(ingest.rebuild(db,self.home,self.options),
                             (first, False, {'added':0,'removed':0,'changed':0}))
            self.options.inbox=None
            self.assertEqual(ingest.rebuild(db,self.home,self.options)[0],first)
        self.options.inbox=self.inbox
        self.options.replace_inbox=True
        self.file.write_text(build.encode([dict(self.row,price=110,rent=5390)]),encoding='utf8')
        with store.catalog(self.home) as db:
            second,_,counts=ingest.rebuild(db,self.home,self.options)
            self.assertEqual(counts,dict(changed=1,added=0,removed=0))
        self.file.write_text(build.encode([dict(self.row,price=-1)]),encoding='utf8')
        with self.assertRaises(ValueError):
            with store.catalog(self.home) as db:
                ingest.rebuild(db,self.home,self.options)
        with store.catalog(self.home) as db:
            self.assertEqual(store.head(db),second)
            store.checkout(db,first)
            self.options.replace_inbox=False
            self.options.inbox=None
            self.options.forget=list(store.read_batches(db))
            self.assertEqual(ingest.rebuild(db,self.home,self.options)[2]['removed'],1)

    def command(self, *parts):
        argv = pipeline.parser().parse_args(parts)
        return pipeline.execute(argv, self.home, self.home/'preview'/'rent.js')

    def test_public_cli_replay(self):
        self.file.write_text(build.encode([self.row]),encoding='utf8')
        first = self.command('build','--inbox-only','--inbox',str(self.inbox))
        self.assertFalse(first['usingArchives'])
        self.assertEqual(first['records'],1)
        self.assertTrue(Path(first['report']).is_file())
        self.assertFalse((self.home/'preview'/'rent.js').exists())
        self.assertTrue(self.command('publish','1')['mapChanged'])
        second_row = dict(self.row, name='测试项目乙',date='2026-11-06')
        self.file.write_text(build.encode([second_row]),encoding='utf8')
        second=self.command('build','--inbox',str(self.inbox),'--publish')
        self.assertEqual(second['records'],2)
        self.assertTrue(second['mapChanged'])
        self.assertEqual(self.command('diff','1','2')['changes'],dict(added=1,removed=0,changed=0))
        self.assertEqual(self.command('report','2')['records'],2)
        self.assertEqual(self.command('rollback','1')['version'],1)
        self.assertTrue(self.command('history')['versions'][0]['matchesMap'])
        self.assertTrue(self.command('rollback','1','--publish')['mapChanged'])
        self.assertFalse(self.command('build')['newVersion'])
        self.assertEqual(self.command('history')['head'],1)
        for args in (['--include','错误区名'],['--end','2000-01-01'],['--exclude','普陀区']):
            with self.assertRaises(ValueError):
                self.command('build',*args,'--publish')
        self.assertEqual(self.command('history')['head'],1)
        self.assertTrue(self.command('history')['versions'][1]['matchesMap'])

    @unittest.skipUnless((build.DATA/'gov.json').is_file(), '需要私有原始数据进行版本回放')
    def test_full_archive_snapshot(self):
        first = self.command('build')
        self.assertEqual(first['version'],1)
        self.assertTrue(self.command('publish')['mapChanged'])
        out = self.home/'preview'/'rent.js'
        payload = out.read_bytes()
        self.assertEqual(payload, store.snapshot_bytes(build.build(build.read('scope.json'))[0]))
        second = self.command('build','--start',self.row['date'],'--end',self.row['date'],'--publish')
        self.assertTrue(second['mapChanged'])
        self.assertLess(second['records'],first['records'])
        self.command('rollback','1','--publish')
        self.assertEqual(out.read_bytes(),payload)
