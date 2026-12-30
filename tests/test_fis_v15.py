import unittest
from unittest.mock import Mock,patch
import json
from urllib.error import HTTPError

from fis_v15 import decode
from fis_v15 import run,pause_until,structured
from fis_v12 import StopPreview
from fis_v10_analysis import engine
from test_fis_v12 import post


class Checks(unittest.TestCase):
    def setUp(self):
        self.v=engine()
        self.sources={"N1":dict(kind="summary",publisher="example.org",url="https://example.org")}
        self.obj=dict(analysis="Evidence points toward a rise",counterargument="Growth could be temporary",
                      why="Short observation window creates uncertainty",analysis_ids=["N1"],why_ids=["N1"],p=25)

    def decode(self,q):
        return decode(q,dict(choices=[dict(message=dict(content=json.dumps(self.obj)))]),self.sources,self.v)

    def test_one_call(self):
        tracker=Mock(pool={"example:free":{"supported_parameters":["structured_outputs"]}},data={})
        tracker.choose.return_value="example:free"
        self.v.update(reliability=tracker,api=Mock(return_value={"choices":[{"message":{"content":json.dumps(self.obj)}}]}))
        with patch("fis_v15.research_context",return_value={"sources":self.sources}):
            packet=structured(post(1),self.v,lambda:None)
        self.assertTrue(packet["comment"]["is_private"])
        self.assertEqual(self.v["calls"],1)
        self.assertEqual(self.v["api"].call_args.args[1]["response_format"]["type"],"json_schema")
        tracker.success.assert_called_once()

    def test_formats(self):
        self.assertEqual(self.decode(post(1))["prediction"]["probability_yes"],.25)
        for t in ("multiple_choice","numeric","discrete"):
            self.obj["forecast"]=[.2,.8] if t=="multiple_choice" else [1,2,5,7,9]
            self.assertTrue(self.decode(post(1,t))["comment"]["is_private"])

    def test_reject(self):
        for ids in ([],["N5"],["N1","unknown"],"N1"):
            self.obj["analysis_ids"]=ids
            with self.assertRaises(StopPreview):
                self.decode(post(1))

    def test_repetition(self):
        self.obj["analysis"]=self.obj["why"]
        with self.assertRaises(StopPreview):
            self.decode(post(1))

    def test_throttle(self):
        self.v["api"]=Mock(side_effect=[HTTPError("url",429,"limit",{"Retry-After":"25"},None),{}])
        with patch("time.sleep") as wait:
            self.assertEqual(self.v["mc_read"](self.v["mc"]),{})
            self.assertAlmostEqual(wait.call_args.args[0],25,delta=1)
        self.assertEqual(self.v["api"].call_count,2)

    def test_stop_after_long_limit(self):
        self.v["api"]=Mock(side_effect=HTTPError("url",429,"limit",{"Retry-After":"600"},None))
        with self.assertRaises(HTTPError):
            self.v["mc_read"](self.v["mc"])
        with self.assertRaises(TimeoutError):
            self.v["mc_read"](self.v["mc"])
        self.assertEqual(self.v["api"].call_count,1)

    def test_cooldown(self):
        self.assertEqual(pause_until(Mock(headers={"Retry-After":"120"}),100),220)
        self.assertEqual(pause_until(Mock(headers={}),100),1900)
        feed=Mock(side_effect=AssertionError)
        mode,stats,_=run(Mock(data={"v15_retry_after":1e11}),feed,feed)
        self.assertEqual((mode,stats["calls"]),("cooldown",0))
        feed.assert_not_called()

    def test_future(self):
        self.v["daily"]=True
        self.assertFalse(self.v["due_for_check"]({"close":"2099-01-01T00:00:00Z"}))
        self.assertTrue(self.v["due_for_check"]({"close":"bad"}))

    def test_separate_series(self):
        tracker=Mock(data={})
        def preview(reader,tracker,analyze):
            tracker.series.append(reader("minibench",0)[0]["id"])
            return {},{}
        with patch("fis_v15.preview",preview):
            for active in (False,True):
                run(tracker,lambda *_:[post(2)] if active else [],lambda *_:[post(1)])
        self.assertEqual(tracker.data,{"v15_practice":[101],"v15_minibench":[102]})
