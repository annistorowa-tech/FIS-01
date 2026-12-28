import unittest
import json
from unittest.mock import Mock
import fis_v10 as t
from fis_v10_analysis import engine, analyze, combine


class Training(unittest.TestCase):
    def setUp(self):
        title = json.loads((t.ROOT/"data/fis-v3.json").read_text())[str(t.QID)]["title"]
        self.q = dict(id=t.QID, title=title, type="binary", status="open",
                      scheduled_close_time="2099-01-01T00:00:00Z", my_forecasts=[{}])
        self.post = dict(id=t.POST, question=self.q)
        self.v = engine()
        self.sources = dict(N1=dict(kind="summary", publisher="example.org", url="https://example.org"))
        self.rows = [dict(p=p, why="[N1]", query="", model=str(p)) for p in (5, 10, 6)]

    def test_read_only(self):
        api = Mock(side_effect=[dict(results=[self.post]), self.post])
        t.rehearsal(api)
        self.assertEqual([x.args for x in api.call_args_list], [(t.AREA,), (t.DETAIL,)])
        self.assertTrue(t.fixed_draft(self.post)["comment"]["is_private"])
        with self.assertRaises(ValueError):
            t.request("questions/forecast/")

    def test_refuse(self):
        with self.assertRaises(ValueError):
            t.rehearsal(lambda _: dict(results=[]))
        for state in ({}, {"my_forecasts": None}, {"my_forecasts": []}):
            self.q.pop("my_forecasts", None)
            self.q.update(state)
            with self.assertRaises(RuntimeError):
                t.rehearsal(Mock(side_effect=[dict(results=[self.post]), self.post]))

    def test_binary(self):
        self.v.update(ask=Mock(side_effect=["topic", *self.rows]),
                      recent=lambda a,b,c: c.update(self.sources),
                      research=lambda *_: None, api=lambda *_: {"data": []})
        out = analyze(self.post, self.v)
        self.assertEqual(out["prediction"]["probability_yes"], .06)
        self.assertIn("https://example.org", out["comment"]["text"])
        self.assertTrue(out["comment"]["is_private"])

    def test_quality(self):
        for rows in (self.rows[:2], self.rows[:2]+[dict(why="N2")], self.rows[:2]+[dict(why="")]):
            with self.assertRaises(ValueError):
                combine(self.post, rows, self.sources, self.v)
        self.sources["N1"]["kind"] = "headline"
        with self.assertRaises(ValueError):
            combine(self.post, self.rows, self.sources, self.v)

    def test_options(self):
        self.q.update(type="multiple_choice", options=["a","b"])
        for x,p in zip(self.rows,[.1,.2,.3]):
            x.update(forecast=dict(a=p,b=1-p))
        out = combine(self.post,self.rows,self.sources,self.v)
        self.assertAlmostEqual(out["prediction"]["probability_yes_per_category"]["a"], .2)

    def test_curves(self):
        for kind,n in [("numeric",200), ("discrete",10)]:
            self.q.update(type=kind, open_lower_bound=False, open_upper_bound=False,
                          scaling=dict(range_min=0,range_max=10,inbound_outcome_count=n))
            for x in self.rows:
                x.update(forecast=[1,2,5,7,9])
            out = combine(self.post,self.rows,self.sources,self.v)
            self.assertEqual(len(out["prediction"]["continuous_cdf"]), n+1)
