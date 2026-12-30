import unittest
from unittest.mock import Mock
from datetime import datetime, timezone, timedelta
from fis_v20 import discover

NOW=datetime(2026,12,30,10,tzinfo=timezone.utc)
END=NOW+timedelta(days=2)


class Discovery(unittest.TestCase):
    def setUp(self):
        self.q=dict(id=7,type="binary",status="open",title="Will the United States attack Oman before 2027?",
                    resolution_criteria="Official statement",scheduled_close_time=(NOW+timedelta(hours=1)).isoformat(),
                    scheduled_resolve_time=END.isoformat())
        self.m=dict(id="23",events=[dict(slug="test-oman")],active=True,closed=False,acceptingOrders=True,
                    description="Market rules",outcomes='["Yes","No"]',question="US strike on Oman in 2026?",endDate=END.isoformat())

    def scan(self,read=None):
        feed={"results":[dict(id=13,question=self.q)]*2}
        return "\n".join(discover(feed,NOW,read or (lambda u:[self.m])))

    def test_alias(self):
        self.assertEqual(self.scan().count("ID 23"),1)

    def test_threshold(self):
        self.q["title"]="Tesla above $450"
        for name in ("Tesla above $400","Tesla below $450","Tesla not above $450"):
            self.m["question"]=name
            self.assertNotIn("ID 23",self.scan())

    def test_unavailable(self):
        for field in ("closed","active","acceptingOrders"):
            self.m[field]=not self.m[field]
            self.assertNotIn("ID 23",self.scan())
            self.m[field]=not self.m[field]
        self.m["endDate"]=(END+timedelta(hours=37)).isoformat()
        self.assertNotIn("ID 23",self.scan())

    def test_page_and_error(self):
        read=Mock(side_effect=[[self.m]*100, TimeoutError()])
        self.assertIn("Частични",self.scan(read))
        self.assertIn("offset=100",read.call_args.args[0])

    def test_links(self):
        self.m["events"][0]["slug"]="bad](https://example.com)"
        self.assertNotIn("ID 23",self.scan())

    def test_existing_and_closed(self):
        self.q["id"]=40831
        self.assertNotIn("ID 23",self.scan())
        self.q.update(id=7,status="closed")
        self.assertNotIn("ID 23",self.scan())

    def test_event_scope(self):
        for left,right in [
            ("China attack or blockade Taiwan","China blockade Taiwan"),
            ("OpenAI file for an IPO","OpenAI IPO"),
            ("non-test nuclear detonation in Iran","Iran nuclear test"),
        ]:
            self.q["title"]=left
            self.m["question"]=right
            self.assertNotIn("ID 23",self.scan())

    def test_threshold_positive(self):
        self.q["title"]="Tesla above $450"
        self.m["question"]="Will Tesla be above $450?"
        self.assertIn("ID 23",self.scan())

    def test_conflicting_rules(self):
        for a,b in [("30 consecutive days","10 calendar days"),
                    ("before January 1, 2028","before 2030"),
                    ("even if conditional","established relations")]:
            self.q["resolution_criteria"]=a
            self.m["description"]=b
            result=self.scan()
            self.assertIn("Отсяти по правила · 1",result)
            self.assertNotIn("ID 23",result)

    def test_opposing_actions(self):
        self.q["title"]="Israel and Saudi Arabia normalize diplomatic relations"
        self.m["question"]="UAE Saudi Arabia sever diplomatic relations"
        self.assertNotIn("ID 23",self.scan())
