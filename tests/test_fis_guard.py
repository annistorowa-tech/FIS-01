import json
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock
from pathlib import Path
from textwrap import dedent
from fis_guard import cutoff, publisher, screen, has_context
from fis_v10_analysis import engine
import fis_v21 as btc

NOW = datetime(2027,1,1,12,tzinfo=timezone.utc)
Q = dict(scheduled_close_time="2027-01-02T01:00:00Z", title="Will any 2026 US-China AI agreement include concessions?")
SUMMARY = "The ministry released a detailed account after negotiations in Brussels. The report lists proposed measures and provides dates for further discussions."


class Guard(unittest.TestCase):
    def setUp(self):
        self.v=engine()
        self.v["now"]=lambda:NOW
        self.sources=dict(N1=dict(kind="summary",publisher="bbc.com",url="https://bbc.com/a"),
                          N2=dict(kind="headline",publisher="example.org",url="https://example.org/b"))
        self.rows=[dict(model=m,p=p,why="[N1] [N2]",query="") for m,p in zip("abc",(55,60,58))]

    def reason(self):
        for row in self.rows:
            self.v["audit"](row,self.sources)
        return screen(self.rows,self.v["evidence_report"](self.rows,self.sources))

    def test_calendar(self):
        self.assertLess(cutoff(Q),NOW)
        for t in ("Will it happen by December 31, 2026?", "Will it happen before 2027-01-01?",
                  "Will it happen in 2026 in Sofia?", "Will it happen before 2027 in London?"):
            self.assertLess(cutoff(dict(Q,title=t)),NOW)
        for t in ("Will the 2026 record be broken in 2027?", "Will X exceed 2026 points?", "Will 2027 GDP grow?"):
            self.assertGreater(cutoff(dict(Q,title=t)),NOW)
        self.assertLess(cutoff(dict(Q,title="Will X win?",resolution_criteria="This resolves Yes if X wins by Dec 31, 2026.")),NOW)
        self.assertGreater(cutoff(dict(Q,title="Will X win?",fine_print="X first won in 2019.")),NOW)
        with self.assertRaises(ValueError):
            cutoff(dict(Q,scheduled_close_time="2027-01-01"))

    def test_citations(self):
        self.assertIsNone(self.reason())
        self.rows[0]["why"]="N2"
        self.assertIsNotNone(self.reason())
        self.rows[0]["why"]="N1 N2 N999"
        self.assertIsNotNone(self.reason())
        self.rows[0]["why"]="N1 N2"
        self.sources["N1"]["kind"]="headline"
        self.assertIsNotNone(self.reason())

    def test_duplicate_models_and_domains(self):
        self.rows[1]["model"]="a:free"
        self.assertIsNotNone(self.reason())
        self.rows[1]["model"]="b"
        self.sources["N2"]["publisher"]="news.bbc.co.uk"
        self.assertEqual(publisher("www.bbc.com"),publisher("news.bbc.co.uk"))
        self.assertIsNotNone(self.reason())

    def test_disagreement(self):
        self.rows[0]["p"]=40
        self.assertIsNone(self.reason())
        self.rows[2]["model"]="b"
        self.assertIsNotNone(self.reason())
        self.rows.pop()
        self.assertIsNotNone(self.reason())

    def test_recency_and_copy(self):
        title="China export concessions"
        self.assertFalse(has_context(title,title*10))
        self.assertTrue(has_context(title,SUMMARY))
        news={}
        add=self.v["add_news"]
        for stamp in [NOW+timedelta(seconds=1),NOW-timedelta(days=31)]:
            add(news,title,title,"https://news.org/a","https://news.org",stamp,SUMMARY)
        self.assertFalse(news)
        for host in ("a.org","b.org"):
            add(news,title,title,"https://"+host+"/a","https://"+host,NOW,SUMMARY)
        self.assertEqual(len(news),1)

    def test_skip_before_ai(self):
        ask=Mock()
        self.v.update(recent=lambda *_:None,ask=ask)
        with self.assertRaises(self.v["Abstain"]):
            self.v["forecast"](dict(Q,title="Will X win?"),strict=True)
        ask.assert_not_called()

    def test_refusal(self):
        result=dict(choices=[dict(message=dict(content='{"abstain":true}'))])
        with self.assertRaises(self.v["Abstain"]):
            self.v["parse_reply"](result,"A")

    def test_complete_practice(self):
        self.v.update(recent=lambda a,b,c:c.update(self.sources),research=lambda *_:None,
                      ask=Mock(side_effect=["topic",*self.rows]),api=lambda *_:{"data":[]})
        estimates,sources=self.v["forecast"](dict(Q,title="Will X win?"),strict=True)
        self.assertIsNone(screen(estimates,self.v["evidence_report"](estimates,sources)))

    def test_bad_book(self):
        market=dict(clobTokenIds='["1","2"]',feesEnabled=False)
        row=dict(at=NOW.isoformat(),end=Q["scheduled_close_time"],condition="x",p=.8)
        def read(url):
            return dict(asset_id=url[-1],timestamp=NOW.timestamp()*1000,market="x",
                        bids=[dict(price=.49,size="inf")],asks=[dict(price=.51,size=1)])
        with self.assertRaisesRegex(ValueError,"invalid level"):
            btc.quote(market,row,read,lambda:NOW)

    def test_overdue(self):
        row=dict(end=NOW.isoformat(),slug="demo",strike=1,p=.6)
        report="\n".join(btc.report({"today":row},NOW))
        self.assertIn("Изтекли без потвърден резултат · 1",report)
        self.assertNotIn("Brier ·",report)

    def test_changed_rules_and_early_close(self):
        from fis_guard import recheck
        q=dict(Q,title="Will X win?",id=1,type="binary",status="open",resolution_criteria="Win")
        self.assertTrue(recheck(q,2,dict(id=2,question=q),NOW))
        for change in (dict(status="closed"),dict(actual_close_time=NOW.isoformat()),dict(id=9),dict(resolution_criteria="Lose")):
            self.assertFalse(recheck(q,2,dict(id=2,question=dict(q,**change)),NOW))

    def test_offline_batch(self):
        import base64
        from unittest.mock import patch
        v=self.v
        q=dict(Q,id=11,status="open",type="binary",resolution_criteria="Announced",
               scheduled_resolve_time="2027-01-03T00:00:00Z")
        active=dict(q,id=12,title="Will China announce export measures in January?")
        feed=dict(results=[dict(id=1,question=q),dict(id=2,question=active)])
        store={v[k]:dict(sha="test",content="e30=") for k in ("gh","pilot_url","stats_url")}
        def api(url,body=None):
            if url=="https://openrouter.ai/api/v1/models":
                return dict(data=[])
            item=store[url.split("?")[0]]
            if body:
                item["content"]=body["content"]
                return dict(content=dict(sha="test"))
            return item
        def mc(url):
            if "?" in url: return feed
            self.assertTrue(url.endswith("/2/"))
            return feed["results"][1]
        v.update(api=api,mc_read=mc,report=Mock(),daily=False,env={"COUNT":"1"},
                 recent=lambda a,b,c:c.update(self.sources),research=lambda *_:None,
                 ask=Mock(side_effect=["topic",*self.rows]))
        source=dedent(Path(".github/workflows/fis-forecast-v1.yml").read_text().split("        run: |\n",1)[1])
        with patch("fis_v20.discover",return_value=[]):
            exec(source[source.index("try:\n    file = api(read_url)"):],v)
        ledger=json.loads(base64.b64decode(store[v["gh"]]["content"]))
        self.assertEqual(list(ledger),["12"])
        self.assertEqual(ledger["12"]["p"],58)
        self.assertEqual(ledger["12"]["spread_pp"],5)
