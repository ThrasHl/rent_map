"""Public data collection tests, never accessing the network."""
from copy import deepcopy
from datetime import date
from pathlib import Path
import unittest

from scripts import build
from src.collectors import sources as s

ROOT = Path(__file__).resolve().parents[1]
from src.collectors.rehearsal import generate
DEMO = generate()
DAY = date.fromisoformat(DEMO['day'])
START = date(2025,12,18)
SCOPE = build.read('scope.json')


def gov_reply(index):
    page = deepcopy(DEMO['gov'][index-1])
    return {'errorCode':'1','dataInfo':{'page':{'totalPages':page['pages'],'currentPage':index},
                                       'info':page['items']}}


class SourceTests(unittest.TestCase):
    def test_gov_whole_unit(self):
        raw = gov_reply(1)
        raw['dataInfo']['info'][0]['hidden'] = 'not stored'
        page = s.gov_page(raw, 1)
        self.assertNotIn('hidden', page['items'][0])
        row, = s.gov_rows(page, DAY)
        self.assertEqual(row['leaseMode'], '整租')
        self.assertTrue(s.eligible(row, SCOPE))
        self.assertEqual(row['date'], DEMO['day'])
        self.assertAlmostEqual(row['price'],6000/60,places=4)
        self.assertEqual(s.gov_form(1)['renttypename'],'整租')
        self.assertEqual(list(s.gov_rows({'items':[dict(page['items'][0],communityname='')]}, DAY)),[])

    def test_stop_on_schema_or_mode_change(self):
        with self.assertRaises(s.SourceError):
            s.gov_page(gov_reply(1),2)
        raw=gov_reply(1)
        raw['dataInfo']['info'][0]['renttypename']='合租'
        with self.assertRaises(s.SourceError):
            s.gov_page(raw,1)
        raw=deepcopy(DEMO['market'])
        raw['listings'][0]['rooms']=[[1,1234]]
        with self.assertRaises(s.SourceError):
            s.sanitize_market(raw,DAY)

    def test_market_preserves_date_and_room_quotes(self):
        market=s.sanitize_market(DEMO['market'],DAY)
        rows=list(s.market_rows(market,DAY,START,SCOPE))
        self.assertEqual(len(rows),3)
        self.assertEqual({(r['rent'],r['area']) for r in rows},{(9000,90),(3000,30),(3600,36)})
        self.assertTrue(all(r['date']<DEMO['day'] and s.eligible(r,SCOPE) for r in rows))
        self.assertFalse(s.eligible(rows[0],dict(SCOPE,exclude=['普陀区','静安区'])))
        self.assertEqual(list(s.market_rows(market,DAY,DAY,SCOPE)),[])

from src.collectors.web import PublicClient


class TransportTests(unittest.TestCase):
    def client(self, replies):
        self.calls=[]
        self.delays=[]
        def fetch(url,form,timeout):
            self.calls.append((url,form,timeout))
            return replies[len(self.calls)-1]
        return PublicClient(s.GOV,dict(timeoutSeconds=8,intervalSeconds=2),fetch,self.delays.append)

    def test_policy_and_delay(self):
        c=self.client([(200,'User-agent: *\nCrawl-delay: 7'),(200,'{"ok":true}')])
        self.assertEqual(c.json(s.GOV_API,s.gov_form(1)),{'ok':True})
        self.assertEqual(self.delays,[7])
        self.assertEqual(self.calls[1][1]['renttypename'],'整租')
        with self.assertRaises(s.SourceError):
            c.get(s.market.MAP)
        self.assertEqual(len(self.calls),2)

    def test_get_timeout_backoff_once_only(self):
        from urllib.error import URLError
        from unittest.mock import Mock
        client=self.client([])
        client.transport=Mock(side_effect=[(200,"User-agent: *\nCrawl-delay: 8"),URLError(TimeoutError()),(200,"ok")])
        self.assertEqual(client.get(s.GOV_INDEX),"ok")
        self.assertEqual((client.requests,client.retries,self.delays),(3,1,[8,16]))
        client=self.client([])
        client.transport=Mock(side_effect=[(404,""),TimeoutError(),TimeoutError()])
        with self.assertRaises(TimeoutError):
            client.get(s.GOV_INDEX)
        self.assertEqual((client.requests,client.retries),(3,1))

    def test_robots_and_form_timeouts_never_retried(self):
        from unittest.mock import Mock
        for replies in [[TimeoutError()],[(404,""),TimeoutError()]]:
            client=self.client([])
            client.transport=Mock(side_effect=replies)
            with self.assertRaises(TimeoutError):
                client.get(s.GOV_API,s.gov_form(1))
            self.assertEqual((client.requests,client.retries),(len(replies),0))

    def test_refusal_or_challenge_stops_source(self):
        for status,text in ((200,'User-agent: *\nDisallow: /'),(403,''),(200,'<html>')):
            with self.subTest(status=status,text=text):
                c=self.client([(status,text)])
                with self.assertRaises(s.SourceError):
                    c.json(s.GOV_API)
                self.assertEqual(len(self.calls),1)
        for res in ((200,'<html>'),(429,''),(301,'')):
            c=self.client([(404,''),res])
            with self.assertRaises(s.SourceError):
                c.json(s.GOV_API)
            self.assertEqual(len(self.calls),2)

from tempfile import TemporaryDirectory
from unittest.mock import patch
from datetime import datetime
from src.collectors import runner


class ResumeTests(unittest.TestCase):
    def setUp(self):
        (ROOT/'work'/'collect').mkdir(parents=True,exist_ok=True)
        tmp=TemporaryDirectory(dir=ROOT/'work'/'collect')
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.cfg=runner.read(ROOT/'config/collect.json')
        self.collector=runner.Collector(self.root,self.cfg,DAY,START,demo=DEMO)

    def test_increment_and_replay(self):
        report=self.collector.run()
        self.assertTrue(report['ok'],report)
        self.assertEqual(report['sources']['gov']['new'],2)
        self.assertEqual(report['sources']['market']['new'],3)
        self.assertEqual(sum(src['requests'] for src in report['sources'].values()),0)
        report=self.collector.run()
        self.assertEqual(report['sources']['gov']['new'],0)
        self.assertEqual(report['sources']['market']['cache_hits'],1)
        self.assertEqual(report['sources']['market']['duplicate'],3)
        self.assertEqual(len(list(self.collector.inbox.glob('*.json'))),2)
        day2=date(2026,12,19)
        c=runner.Collector(self.root,dict(self.cfg,sources=['gov']),day2,START,demo=DEMO)
        self.assertEqual(c.run()['sources']['gov']['status'],'monthly_snapshot_kept')

    def test_failure_preserves_pages(self):
        with patch.object(self.collector,'fetch_gov',side_effect=[DEMO['gov'][0],s.SourceError('中断')]):
            r=self.collector.run()
            self.assertEqual(r['sources']['gov']['pages'],1)
            self.assertFalse(r['ok'])
            self.assertFalse(list(self.collector.inbox.glob('gov-*.json')))
            self.assertEqual(r['sources']['market']['new'],3)
            self.assertEqual(runner.read(self.root/'failures.jsonl')['next_page'],2)
        with patch.object(self.collector,'fetch_gov',return_value=DEMO['gov'][1]) as f:
            r=self.collector.run()
            self.assertTrue(r['ok'])
            self.assertEqual(r['sources']['gov']['cache_hits'],1)
            self.assertEqual(r['sources']['gov']['new'],2)
            self.assertEqual(f.call_count,1)
            self.assertEqual(f.call_args.args[1],2)

    def test_single_instance_and_day_guard(self):
        with runner.exclusive(self.root):
            with self.assertRaises(s.SourceError):
                with runner.exclusive(self.root):
                    pass
        c=runner.Collector(self.root,self.cfg,DAY,START,clock=lambda:datetime(2026,12,19))
        self.assertRaises(s.SourceError,c.check_date)
        with self.assertRaises(ValueError):
            runner.check_config(dict(self.cfg,intervalSeconds=0))

from scripts import collect
from datetime import time
from contextlib import redirect_stdout
from io import StringIO


class WorkflowTests(unittest.TestCase):
    def test_schedule_and_window(self):
        local=datetime(2026,12,18,23,30,tzinfo=runner.SHANGHAI)
        self.assertEqual(collect.next_run(local,time(8,30)),
                         datetime(2026,12,19,8,30,tzinfo=runner.SHANGHAI))
        self.assertEqual(collect.window(DAY,collect.options(['run'])),(START,date(2026,12,17)))
        self.assertEqual(collect.window(date(2024,3,1),collect.options(['run']))[0],date(2023,3,1))
        with redirect_stdout(StringIO()),patch.object(collect,'once') as once:
            self.assertEqual(collect.main(['schedule','--preview','--at','08:30']),0)
            once.assert_not_called()

    def test_demo_merge_and_publish_gate(self):
        (ROOT/'work'/'collect').mkdir(parents=True,exist_ok=True)
        with TemporaryDirectory(dir=ROOT/'work'/'collect') as folder,redirect_stdout(StringIO()):
            work=Path(folder)
            with patch.object(PublicClient,'_fetch',side_effect=AssertionError('offline only')):
                self.assertEqual(collect.once(collect.options(['demo']),work),0)
            self.assertFalse((work/'inbox').exists())
            data=runner.read(work/'demo/preview.json')
            self.assertEqual(len(data['rows']),5)
            self.assertTrue(all(r['url'].startswith('https://example.invalid/') for r in data['rows']))
            self.assertTrue(any(r['source']=='模拟·上海市住房租赁公共服务平台' and
                                r['date']==DEMO['day'] and r['leaseMode']=='整租' for r in data['rows']))
            cmd=collect.pipeline_command(collect.options(['run','--build']),START,DAY,work)
            self.assertNotIn('--publish',cmd)
            self.assertEqual(cmd[-1],str(work/'inbox'))
            args=collect.options(['run','--build','--publish'])
            with patch.object(PublicClient,'_fetch',return_value=(403,'')),patch.object(collect.subprocess,'run') as run:
                self.assertEqual(collect.once(args,work),1)
                run.assert_not_called()


    def test_public_pipeline_and_build_failure(self):
        (ROOT/'work'/'collect').mkdir(parents=True,exist_ok=True)
        args=collect.options(['run','--source','gov','--build','--inbox-only'])
        with TemporaryDirectory(dir=ROOT/'work'/'collect') as folder,redirect_stdout(StringIO()):
            work=Path(folder)
            with patch.object(runner.Collector,'fetch_gov',side_effect=DEMO['gov']), \
                 patch.object(collect.subprocess,'run',return_value=collect.subprocess.CompletedProcess([],1)) as run:
                self.assertEqual(collect.once(args,work),1)
                self.assertIn('--inbox-only',run.call_args.args[0])
                self.assertNotIn('--publish',run.call_args.args[0])
                self.assertEqual(runner.read(work/'failures.jsonl')['source'],'pipeline')
                self.assertFalse(runner.read(work/'latest.json')['ok'])
