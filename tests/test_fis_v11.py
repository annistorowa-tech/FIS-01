import unittest
from datetime import datetime, timezone, timedelta
from fis_v11 import scan, read, preseason

NOW = datetime(2026,12,29,tzinfo=timezone.utc)


def post(i,kind="binary",minutes=180,**kw):
    return dict(id=i+100,question=dict(id=i,status="open",title="Test",type=kind,
            scheduled_close_time=(NOW+timedelta(minutes=minutes)).isoformat(),**kw))


def run_scan(rows):
    return scan("minibench",lambda e,o: rows[o:o+50],lambda: NOW)


class TestMonitor(unittest.TestCase):
    def test_preseason(self):
        self.assertTrue(preseason("spring-futureeval-2027", NOW))
        self.assertFalse(preseason("minibench", NOW))
        self.assertFalse(preseason("spring-futureeval-2027", NOW+timedelta(days=28)))

    def test_deadlines(self):
        c,end,left = run_scan([post(1),post(2,minutes=11),post(3,minutes=10)])
        self.assertEqual((c["checked"],c["excluded"],left),(2,1,1))
        self.assertEqual(end,NOW+timedelta(minutes=1))

    def test_formats(self):
        scale = dict(range_min=0,range_max=10,inbound_outcome_count=10)
        kw = dict(open_lower_bound=False,open_upper_bound=False,scaling=scale)
        c,_,_ = run_scan([post(1),post(2,"multiple_choice", options=["a","b"]),
                           post(3,"numeric",**kw),post(4,"discrete",**kw)])
        self.assertEqual(c["checked"],4)

    def test_incomplete(self):
        c,_,_ = run_scan([post(1,"numeric"),post(2,"multiple_choice",options=[]),{},post(4)])
        self.assertEqual((c["invalid"],c["unsupported"],c["checked"]),(2,1,1))

    def test_pages(self):
        c,_,_ = run_scan([post(i) for i in range(1,52)]+[post(1)])
        self.assertEqual((c["duplicate"],c["checked"]),(1,51))
        with self.assertRaises(RuntimeError):
            run_scan([post(1)]*500)

    def test_empty_and_failure(self):
        self.assertEqual(run_scan([]),({},None,None))
        with self.assertRaises(ValueError):
            read("unexpected",0)
        with self.assertRaises(TimeoutError):
            scan("minibench",lambda *_: self.fail_feed())

    def fail_feed(self):
        raise TimeoutError
