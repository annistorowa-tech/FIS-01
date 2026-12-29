import json
import unittest
from datetime import datetime, timezone, timedelta
from urllib.error import HTTPError

from fis_v12 import preview, engine

NOW = datetime.now(timezone.utc)


def post(i, kind="binary", minutes=90):
    return dict(id=i+100,question=dict(id=i,status="open",title="Example election",
        scheduled_close_time=(NOW+timedelta(minutes=minutes)).isoformat(), type=kind,
        options=["a","b"],open_lower_bound=False,open_upper_bound=False,
        scaling=dict(range_min=0,range_max=10,inbound_outcome_count=10),
        my_forecasts="DO_NOT_INCLUDE",aggregations="DO_NOT_INCLUDE"))


class TestPreview(unittest.TestCase):
    def setUp(self):
        self.v = engine()
        self.v["recent"] = lambda a,b,c:c.update(N1=dict(kind="summary",url="https://example.org",publisher="example.org"))
        self.v["research"] = lambda *_:None
        self.v["ask"] = lambda *_: "alternate"
        self.v["api"] = self.reply
        self.why = "Evidence [N1]"
        self.value = None
        self.now = NOW

    def reply(self,url,body):
        self.assertEqual(url,"https://openrouter.ai/api/v1/chat/completions")
        self.assertEqual(body["model"],"openrouter/free")
        self.assertNotIn("DO_NOT_INCLUDE",str(body))
        response = dict(p=25,why=self.why,forecast=self.value)
        return dict(choices=[dict(finish_reason="stop",message=dict(content=json.dumps(response)))])

    def preview(self,rows):
        def reader(event,offset):
            self.assertEqual(event,"minibench")
            return rows
        return preview(reader,lambda:self.now,lambda:self.v)

    def test_priority(self):
        stats, packets = self.preview([post(3),post(1,minutes=20),post(1),post(4,minutes=2),post(2,minutes=30)])
        self.assertEqual(list(packets),[1,2])
        self.assertEqual(stats["duplicate"],1)
        self.assertEqual(stats["calls"],6)
        self.assertTrue(packets[1]["comment"]["is_private"])
        self.assertEqual(packets[1]["prediction"]["probability_yes"],.25)

    def test_other_types(self):
        for kind in ("multiple_choice","numeric","discrete"):
            self.value = {"a":.2,"b":.8} if kind=="multiple_choice" else [1,2,5,7,9]
            self.assertEqual(self.preview([post(1,kind)])[0]["validated"],1)

    def test_invalid_source(self):
        self.why = "[N99]"
        stats, packets = self.preview([post(1)])
        self.assertFalse(packets)
        self.assertEqual(stats["invalid_citations"],1)

    def test_no_news(self):
        self.v["recent"] = lambda *_: None
        stats, packets = self.preview([post(1)])
        self.assertEqual(stats["calls"],0)
        self.assertFalse(packets)

    def test_weak_evidence(self):
        self.v["recent"] = lambda a,b,c:c.update(N1=dict(kind="headline",publisher="example.org"))
        stats, packets = self.preview([post(1)])
        self.assertFalse(packets)
        self.assertEqual(stats["insufficient_sources"],1)

    def test_expired_after_review(self):
        def slow(url,body):
            if self.v["calls"]==3:
                self.now += timedelta(hours=2)
            return self.reply(url,body)
        self.v["api"] = slow
        stats, packets = self.preview([post(1)])
        self.assertFalse(packets)
        self.assertEqual(stats["expired"],1)

    def test_throttle(self):
        def fail(*_):
            raise HTTPError("url",429,"limit",None,None)
        self.v["api"] = fail
        stats, packets = self.preview([post(1),post(2)])
        self.assertEqual(stats["calls"],1)
        self.assertEqual(stats["http_429"],1)

    def test_timeout_retry(self):
        def slow(url,body):
            if self.v["calls"]==1:
                raise TimeoutError
            return self.reply(url,body)
        self.v["api"] = slow
        stats, packets = self.preview([post(1)])
        self.assertEqual(stats["calls"],4)
        self.assertEqual(stats["validated"],1)

    def test_empty(self):
        self.assertEqual(self.preview([])[0]["calls"],0)
