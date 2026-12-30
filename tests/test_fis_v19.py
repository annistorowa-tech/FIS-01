import unittest
from unittest.mock import patch, Mock
from datetime import datetime, timezone, timedelta
import fis_v19 as m


class Market(unittest.TestCase):
    def setUp(self):
        self.at = datetime(2026,12,30,10,tzinfo=timezone.utc)
        self.q = dict(id=44184,resolution_criteria="a",fine_print="b",
                      scheduled_close_time="2026-12-31T12:00:00Z")
        self.contracts = [dict(id=i,description="rule",closed=False,active=True,
                        acceptingOrders=True,endDate="2026-12-31T21:00:00Z",
                        groupItemTitle=t,outcomes='["Yes","No"]',clobTokenIds='["1","2"]',
                        conditionId="test") for i,t in [(m.TOP,">$8,000"),(m.BAND,"$7,500-$8,000")]]
        self.book = dict(asset_id="1", market="test", timestamp=int(self.at.timestamp()*1000),
                         bids=[dict(price=".09",size="1"),dict(price=".1",size="1")],
                         asks=[dict(price=".14",size="1"),dict(price=".12",size="1")])

    def quote(self, seconds=0):
        read = Mock(side_effect=[dict(slug=m.SLUG,closed=False,active=True,markets=self.contracts),
                                 self.book,self.book])
        with patch.object(m,"RULE",m.digest("rule")), patch.object(m,"PAIRS",{self.q["id"]:(42,m.digest("a\nb"))}):
            return m.snapshot(self.q,42,self.at,read,lambda:self.at+timedelta(seconds=seconds))

    def test_midpoint(self):
        self.assertAlmostEqual(self.quote()["probability"],.11)
        self.q["id"]=40831
        self.assertAlmostEqual(self.quote()["probability"],.22)
        self.assertEqual(self.quote()["kind"],"context")

    def test_clock(self):
        self.assertEqual(self.quote(61)["skip"],"late")
        self.book["timestamp"]-=121000
        self.assertEqual(self.quote()["skip"],"stale")

    def test_spread(self):
        self.book["bids"]=[]
        self.assertEqual(self.quote()["skip"],"spread")
        self.book["asks"]=[dict(price=".002",size="1")]
        self.assertNotIn("probability",self.quote())
        self.assertEqual(self.quote()["kind"],"one-sided")

    def test_identity(self):
        self.book["asset_id"]="2"
        self.assertEqual(self.quote()["skip"],"identity")
        self.contracts[0]["description"]="changed"
        self.assertEqual(self.quote()["skip"],"contract")

    def test_no_request(self):
        read=Mock()
        self.assertIsNone(m.snapshot(dict(id=9),1,self.at,read,None))
        self.assertEqual(m.snapshot(self.q,1,self.at,read,None)["skip"],"rules")
        read.assert_not_called()

    def test_score(self):
        row=dict(market_v19=self.quote(),post=44176,p=20,y="no",via="manual")
        def result():
            return "\n".join(m.report({"44184":row}))
        self.assertNotIn("Brier",result())
        row["via"]="API"
        self.assertIn("0.0121",result())
        row["market_v19"]["kind"]="context"
        self.assertNotIn("Brier",result())
