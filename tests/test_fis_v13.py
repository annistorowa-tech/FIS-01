import json
import tempfile
from io import BytesIO
from unittest.mock import patch
import unittest
from pathlib import Path
from urllib.error import HTTPError

from fis_v12 import preview,engine
from fis_v13 import Reliability, PREFERRED, CATALOG, allowed
from test_fis_v12 import post


def spec(key):
    return dict(id=key,pricing=dict(prompt="0",completion="0"),context_length=32000,
                supported_parameters=["response_format"])


class TestReliability(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)/"metrics.json"
        self.t = Reliability(self.path)
        self.config = engine()
        self.config["api"] = self.api
        self.config["recent"] = lambda a,b,c:c.update(N1=dict(kind="summary",url="https://example.org",publisher="example.org"))
        self.config["research"] = lambda *_:None
        self.requests = []
        self.failure = None

    def api(self,url,body=None):
        if url==CATALOG:
            return dict(data=[spec(k) for k in PREFERRED])
        self.assertIn(body["model"],PREFERRED)
        self.assertEqual(body["provider"]["max_price"],dict(prompt=0,completion=0,request=0))
        self.requests.append(body["model"])
        if self.failure and len(self.requests)==1:
            raise self.failure
        return dict(choices=[dict(finish_reason="stop",
                message=dict(content=json.dumps(dict(p=30,why="Summary [N1]"))))])

    def run_one(self):
        return preview(reader=lambda *_:[post(1)], setup=lambda:self.config, tracker=self.t)

    def test_paid_excluded(self):
        for k in ["prompt","completion","request"]:
            item = spec(PREFERRED[0])
            item["pricing"][k] = "0.001"
            self.assertFalse(allowed(item))
        self.assertFalse(allowed(spec("vendor/paid")))
        self.assertFalse(allowed({}))
        with self.assertRaises(RuntimeError):
            self.t.load(lambda _: {"data":[]})

    def test_retry_and_metrics(self):
        self.failure = TimeoutError()
        stats,packets = self.run_one()
        self.assertEqual(stats["validated"],1)
        self.assertEqual(len(set(self.requests)),4)
        other = Reliability(self.path)
        self.assertEqual(other.series,[1])
        self.assertEqual(other.models[self.requests[0]],[0,1])
        other.load(self.api)
        self.assertNotEqual(other.choose(),self.requests[0])
        self.assertNotIn("Summary",self.path.read_text())

    def test_no_retry_on_auth_or_quota(self):
        self.failure = HTTPError("url",429,"limit",None,None)
        self.assertFalse(self.run_one()[1])
        self.assertEqual(len(self.requests),1)

    @patch("fis_v12.time.sleep")
    def test_provider_only_throttle(self,sleep):
        data = {"error":{"message":"Provider returned error","metadata":{
            "provider_name":"Example","raw":"temporarily rate-limited upstream"}}}
        self.failure = HTTPError("url",429,"limit",{"Retry-After":"8"},BytesIO(json.dumps(data).encode()))
        self.assertEqual(self.run_one()[0]["validated"],1)
        self.assertNotEqual(*self.requests[:2])
        sleep.assert_called_once_with(8)

    def test_distinct_streak(self):
        for i in [1,1,2,3,4,5]:
            self.t.finish(i,True)
        self.assertEqual(len(Reliability(self.path).series),5)
        self.assertEqual(self.run_one()[0]["new"],0)
        self.assertEqual(self.requests,[])
        self.t.finish(6,False)
        self.assertEqual(Reliability(self.path).series,[])

    def test_history(self):
        from fis_v13 import live_tracker
        with patch.object(Path,"exists",return_value=False):
            tracker = live_tracker()
        tracker.load(self.api)
        self.assertEqual(tracker.choose(),"nvidia/nemotron-3.5-super-vl:free")
        self.assertEqual(tracker.series,[])

    def test_one_model(self):
        self.t.load(lambda _: {"data":[spec(PREFERRED[0])]})
        self.assertIsNone(self.t.choose(PREFERRED[0]))
