import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

from fis_v12 import engine, preview, StopPreview
from fis_v13 import CATALOG, PREFERRED, Reliability
from fis_v14 import economy, economy_tracker, validate
from test_fis_v12 import post
from test_fis_v13 import spec


class EconomyTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)/"stats.json"
        self.t = self.tracker()
        self.v = engine()
        self.sources = {"N1":dict(kind="summary",publisher="example.org",url="https://example.org")}
        self.v["recent"] = lambda a,b,c:c.update(self.sources)
        self.v["research"] = lambda *_:None
        self.v["ask"] = lambda *_:self.fail("Extra AI call")
        self.v["api"] = self.api
        self.obj = dict(analysis="Evidence summary [N1]",counterargument="Recent changes could reverse",
                        why="Estimate remains uncertain [N1]",p=23)
        self.calls = 0

    def tracker(self):
        with patch("fis_v14.live_tracker",return_value=Reliability(self.path)):
            return economy_tracker()

    def reply(self):
        return dict(choices=[dict(message=dict(content=json.dumps(self.obj)),finish_reason="stop")])

    def api(self,url,body=None):
        if url==CATALOG:
            return dict(data=[spec(k) for k in PREFERRED])
        self.assertEqual(url,self.v["router"])
        self.assertNotIn("DO_NOT_INCLUDE",str(body))
        self.assertTrue(body["model"].endswith(":free"))
        self.assertEqual(set(body["provider"]["max_price"].values()),{0})
        self.calls += 1
        return self.reply()

    def batch(self,posts):
        return preview(reader=lambda *_:posts,setup=lambda:self.v,tracker=self.t,analyze=economy)

    def test_baseline_not_duplicated(self):
        self.assertEqual(sum(m[1] for m in self.t.models.values()),4)
        self.t.finish(1,False)
        self.assertEqual(sum(m[1] for m in self.tracker().models.values()),4)

    def test_limit_and_cache(self):
        stats,packets = self.batch([post(1),post(1),post(2),post(3)])
        self.assertEqual((stats["validated"],self.calls),(2,2))
        self.assertEqual(packets[1]["prediction"]["probability_yes"],.23)
        self.assertTrue(packets[1]["comment"]["is_private"])
        self.assertEqual(self.tracker().series,[1,2])
        self.assertEqual(Reliability(self.path).series,[])
        self.assertNotIn("Evidence",self.path.read_text())

    def test_no_retry(self):
        self.obj["why"]="Invented source [N2]"
        stats,packets = self.batch([post(1)])
        self.assertEqual(stats["invalid_citations"],1)
        self.assertFalse(packets)
        self.assertEqual(self.calls,1)

    def test_no_sources(self):
        self.sources.clear()
        stats,packets = self.batch([post(1)])
        self.assertEqual(stats["no_news"],1)
        self.assertEqual(self.calls,0)

    def test_weak_sources(self):
        self.sources["N1"]["kind"]="headline"
        with self.assertRaises(StopPreview):
            validate(post(1),self.reply(),self.sources,self.v)

    def test_missing_counterargument(self):
        del self.obj["counterargument"]
        self.assertFalse(self.batch([post(1)])[1])

    def test_non_binary(self):
        for kind in ("multiple_choice","numeric","discrete"):
            self.obj["forecast"] = {"a":.25,"b":.75} if kind=="multiple_choice" else [1,2,5,7,9]
            packet = validate(post(1,kind),self.reply(),self.sources,self.v)
            self.assertTrue(packet["comment"]["is_private"])

    def test_quota(self):
        def blocked(*_):
            raise HTTPError("url",429,"limit",None,None)
        self.reply = blocked
        stats,packets = self.batch([post(1),post(2)])
        self.assertFalse(packets)
        self.assertEqual((self.calls,stats["http_429"]),(1,1))
