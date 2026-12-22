"""End-to-end adapter contracts. No site is contacted."""
from contextlib import chdir
from datetime import date, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import unittest

from scripts import build
from src.collectors import intake, sources, runner, catalog
from src.collectors.web import PublicClient
from scripts import collect


DAY=date(2026,12,20)
START=date(2025,12,20)
SCOPE=build.read('scope.json')


def item(**kw):
    row=dict(source='测试甲',kind='市场挂牌',name='示例公寓',station='徐家汇',
             url='https://example.org/1',rent=5000,area=50,price=100,count=1,
             date='2026-06-01',month='2026-06',leaseMode='整租',areaBasis='整套面积',
             note='测试挂牌',evidence='同一挂牌的整租月租和计价面积。')
    row.update(kw)
    return row


class IntakeTests(unittest.TestCase):
    def norm(self, r):
        return intake.normalized(r,SCOPE,DAY,START)

    def test_shared_real_room_has_priority(self):
        room=item(leaseMode='合租',areaBasis='房间面积',roomArea=20,
                  totalArea=215.0,area=20,bedrooms=5,halls=3)
        self.assertEqual(self.norm(room)['price'],250)
        for changes in [dict(roomArea=215.0),dict(area=215.0),
                        dict(totalArea=15),dict(roomArea=0)]:
            with self.assertRaises((ValueError,sources.SourceError)):
                self.norm(dict(room,**changes))
        with self.assertRaises(sources.SourceError):
            self.norm(item(leaseMode='合租',areaBasis='房间面积'))

    def test_shared_floor_plan_requires_evidence(self):
        raw=item(leaseMode='合租',areaBasis='户型估算',area=215.0,
                 rent=6250,bedrooms=5,halls=3,totalArea=215.0)
        got=self.norm(raw)
        self.assertAlmostEqual(got['area'],215.0/8.6)
        self.assertAlmostEqual(got['price'],6250*8.6/215.0,places=4)
        self.assertEqual(raw['area'],215.0)
        for changes in [dict(bedrooms=1),dict(leaseMode='整租'),dict(halls=-1),dict(evidence='')]:
            with self.assertRaises((ValueError,sources.SourceError)):
                self.norm(dict(raw,**changes))

    def test_outside_locations_and_bad_inputs(self):
        for station in ('松江大学城','滴水湖','嘉定北','金山卫','朱家角','奉贤新城'):
            self.assertIsNone(self.norm(item(station=station)))
        self.assertIsNone(self.norm(item(meters=1501)))
        for changes in [dict(date='2026-12-22',month='2026-12'),dict(month='2026-01'),
                        dict(leaseMode='未注明'),dict(unreviewed='x'),dict(area=20),
                        dict(area=float('inf')),dict(rent=True),dict(leaseMode='项目')]:
            with self.assertRaises((ValueError,sources.SourceError)):
                self.norm(item(**changes))

    def test_portal_monthly_dedup_and_shared_supply(self):
        a=self.norm(item(source='相寓'))
        b=self.norm(item(source='我爱我家',url='https://example.org/2',date='2026-06-20'))
        self.assertTrue(set(intake.identities(a)) & set(intake.identities(b)))
        self.assertFalse(set(intake.identities(a)) & set(intake.identities(dict(b,rent=5700))))
        p=item(leaseMode='项目',areaBasis='项目公示',kind='公租房',count=12)
        del p['rent'],p['area']
        self.assertEqual(self.norm(p)['count'],12)

    def test_duplicate_check_accepts_project_relative_inbox(self):
        work=build.ROOT/'work'
        work.mkdir(exist_ok=True)
        with TemporaryDirectory(dir=work) as folder:
            box=Path(folder)
            row=self.norm(item())
            runner.write(box/'batch.json',[row])
            info={'duplicate':0}
            with chdir(build.ROOT):
                self.assertEqual(intake.unique([row],box.relative_to(build.ROOT),info,archives=False),[])
            self.assertEqual((info['new'],info['duplicate']),(0,1))

    def test_actual_protocol_and_offline_replay(self):
        work=build.ROOT/'work'
        work.mkdir(exist_ok=True)
        with TemporaryDirectory(dir=work) as folder:
            cfg=dict(sources=['taiwu'],timeoutSeconds=8,intervalSeconds=2,govPages=1,useArchives=False)
            c=runner.Collector(Path(folder),cfg,DAY,START,clock=lambda:datetime(2026,12,20))
            with patch.object(catalog.ONLINE['taiwu'],'collect',return_value=[(2,[item(),item()])]) as fetch:
                first=c.run()['sources']['taiwu']
                self.assertEqual((first['eligible'],first['new'],first['duplicate']),(2,1,1))
                again=c.run()['sources']['taiwu']
                self.assertEqual((again['cache_hits'],again['new']),(1,0))
                self.assertEqual(fetch.call_count,1)
            with patch.object(catalog.LOCAL['taiwu'],'read_local',return_value=[item()]):
                replay=c.run([Path(folder)/'example'])
                self.assertTrue(replay['ok'])
                self.assertEqual(replay['sources']['taiwu']['requests'],0)
                self.assertEqual(replay['sources']['taiwu']['new'],0)
            with patch.object(catalog.LOCAL['taiwu'],'read_local',return_value=[item(name='另一个地点'),item(price=9999)]):
                self.assertFalse(c.run([Path(folder)/'example'])['ok'])
                self.assertEqual(len(list(c.inbox.glob('*.json'))),1)

    def test_robots_wildcard_query_and_longest_rule(self):
        rules='User-agent: *\nDisallow: /?\nDisallow: /hidden/*.html\nAllow: /hidden/public.html\n'
        client=PublicClient('https://example.org',dict(timeoutSeconds=5,intervalSeconds=3),
                            lambda *a:(200,rules),lambda delay:None)
        client.check('https://example.org/allowed/')
        client.check('https://example.org/hidden/public.html')
        for url in ('https://example.org/?key=1','https://example.org/hidden/test.html',
                    'https://elsewhere.example.org/allowed/'):
            self.assertRaises(sources.SourceError,client.check,url)

    def test_registry_and_cli(self):
        for name,adapter in catalog.ONLINE.items():
            with self.subTest(name=name):
                self.assertTrue(adapter.BASE.startswith('https://'))
                self.assertTrue(callable(adapter.collect))
                self.assertEqual(collect.options(['run','--source',name]).source,[name])
        for name,adapter in catalog.LOCAL.items():
            self.assertTrue(callable(adapter.read_local))
            self.assertEqual(collect.options(['local','--source',name,'--file','example']).source,[name])

    def test_drop_folder_never_fetches_and_retries_failures(self):
        work=build.ROOT/'work'
        work.mkdir(exist_ok=True)
        with TemporaryDirectory(dir=work) as folder:
            root=Path(folder)
            drop=root/'drop'/'five'
            drop.mkdir(parents=True)
            cfg=dict(sources=['gov'],govPages=1,timeoutSeconds=5,intervalSeconds=3,useArchives=False)
            file=drop/'test.txt'
            file.write_text('example',encoding='utf8')
            with patch.object(runner,'now',return_value=datetime(2026,12,20)), \
                 patch.object(runner.Collector,'check_date'), \
                 patch.object(PublicClient,'_fetch',side_effect=AssertionError), \
                 patch.object(catalog.LOCAL['five'],'read_local',return_value=[item()]) as read:
                self.assertEqual(collect.scan(root,cfg,DAY,START)['five']['new'],1)
                self.assertEqual(collect.scan(root,cfg,DAY,START),{})
                self.assertEqual(read.call_count,1)
                file.write_text('bad',encoding='utf8')
                read.return_value=[item(price=1234)]
                self.assertEqual(collect.scan(root,cfg,DAY,START)['five']['status'],'failed')
                read.return_value=[item()]
                self.assertEqual(collect.scan(root,cfg,DAY,START)['five']['duplicate'],1)
