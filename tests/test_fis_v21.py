import json
import unittest
from unittest.mock import Mock, patch
from datetime import datetime, timedelta, timezone
from pathlib import Path
from textwrap import dedent
import fis_v21 as v

NOW=datetime(2026,12,30,13,tzinfo=timezone.utc)
END=NOW+timedelta(hours=4)
ROW=dict(id="1",condition="c",p=.85,at=NOW.isoformat(),end=END.isoformat(),slug="demo",strike=48000)


class Pilot(unittest.TestCase):
    def test_strict_closes(self):
        bars=[[0,0,0,0,100,0,int(NOW.timestamp()*1000)-1-i*3600000] for i in range(999,-1,-1)]
        bars.append([0,0,0,0,999,0,int(NOW.timestamp()*1000)+1])
        result=v.estimate(bars,100,100,NOW,END)
        self.assertEqual((result["n"],result["hits"]),(996,0))
        del bars[8]
        with self.assertRaises(ValueError):
            v.estimate(bars,100,100,NOW,END)

    def quote(self,p,age=0):
        m=dict(clobTokenIds='["1","2"]',feesEnabled=True,feeSchedule=dict(exponent=1,rate=.01))
        def book(url):
            t=url[-1]
            bid,ask=(.81,.83) if t=="1" else (.17,.19)
            return dict(asset_id=t,market="c",timestamp=(NOW.timestamp()-age)*1000,
                        bids=[dict(price=bid,size=3)],asks=[dict(price=ask,size=3)])
        return v.quote(m,dict(ROW,p=p),book,lambda:NOW)

    def test_fee(self):
        self.assertIsNone(self.quote(.881)["side"])
        self.assertAlmostEqual(self.quote(.90)["cost"],.831411)
        self.assertEqual(self.quote(.65)["side"],"No")

    def test_stale(self):
        with self.assertRaises(ValueError):
            self.quote(.9,121)

    def test_schedule(self):
        read=Mock()
        v.run({"2026-12-30":ROW},read,lambda:NOW,True)
        v.run({},read,lambda:NOW,False)
        v.run({},read,lambda:NOW+timedelta(days=15),True)
        read.assert_not_called()

    def test_confirm(self):
        m=dict(id="1",conditionId="c",closed=True,outcomes='["Yes","No"]',outcomePrices='["1","0"]')
        row=ROW.copy()
        book=dict(closed=True,condition_id="c",tokens=[dict(outcome="No",winner=True)])
        with patch.object(v,"rule",return_value=v.RULE):
            with self.assertRaises(ValueError):
                v.settle(row,m,lambda _:book)
            self.assertNotIn("result",row)
            book["tokens"][0]["outcome"]="Yes"
            v.settle(row,m,lambda _:book)
            self.assertEqual(row["result"],"Yes")

    def test_report(self):
        rows={"one":dict(ROW,result="Yes",side=None,mid=.82)}
        text="\n".join(v.report(rows,NOW))
        self.assertIn("0.0324",text)
        self.assertIn("Доходност не",text)
        rows["two"]=dict(ROW,result="No",side="No",cost=.20,mid=.82)
        self.assertIn("+0.8000","\n".join(v.report(rows,NOW)))

    def test_daily_integration(self):
        from fis_v10_analysis import engine
        import base64
        scope=engine()
        source=dedent(Path(".github/workflows/fis-forecast-v1.yml").read_text().split("        run: |\n",1)[1])
        compile(source,"daily","exec")
        part=source[source.index("try:\n    import sys\n    if env.get"):source.index("def checkpoint():")]
        store={"sha":"test","content":"e30="}
        def api(url,data=None):
            if data:
                self.assertEqual(url,scope["pilot_url"])
                store.update(data)
            return store
        scope.update(api=api,now=lambda:NOW,daily=True)
        realistic = dict(ROW, **self.quote(.85))
        with patch.object(v,"observe",return_value=realistic) as observe:
            exec(part,scope)
            self.assertIn("Виртуален пилот",scope["dashboard"]({}))
            exec(part,scope)
            self.assertIn("Виртуален пилот",scope["dashboard"]({}))
            observe.assert_called_once()
        self.assertEqual(json.loads(base64.b64decode(store["content"])),{"2026-12-30":realistic})

    def test_calendar_guard(self):
        from fis_v10_analysis import engine
        cutoff=engine()["cutoff"]
        q=dict(scheduled_close_time="2027-01-01T08:00:00Z")
        for ending in ("before 2027?", "before January 1, 2027?", "in 2026?"):
            self.assertEqual(cutoff(dict(q,title="Will X happen "+ending)),
                             datetime(2027,1,1,tzinfo=timezone.utc))
        self.assertEqual(cutoff(dict(q,title="Will X happen before 2027 ends?")).hour,8)
        self.assertEqual(cutoff(dict(q,title="Before 2027?",actual_close_time="2026-12-30T00:00:00Z")).day,30)

    def test_pending_then_verified(self):
        from fis_v10_analysis import engine
        scope=engine()
        row=dict(at=NOW.isoformat(),post=1,p=65)
        q=dict(type="binary",status="resolved",resolution=None)
        scope["record_result"](row,q)
        self.assertTrue(row["resolution_pending"])
        self.assertNotIn("y",row)
        self.assertIn("без достъпен отговор",scope["dashboard"]({"1":row}))
        scope["record_result"](row,dict(q,resolution="No"))
        self.assertNotIn("resolution_pending",row)
        self.assertEqual((row["y"],row["via"]),("no","API"))

    def test_late_exclusion(self):
        from fis_v10_analysis import engine
        scope=engine()
        row=dict(at=NOW.isoformat(),post=1,p=65)
        scope["record_result"](row,dict(type="binary",status="resolved",resolution="yes",
                                        actual_close_time=NOW.isoformat()))
        self.assertEqual(row["y"],"yes")
        self.assertFalse(scope["performance"]({"1":row})[0]["Общо"])
        self.assertIn("Извън статистиката",scope["dashboard"]({"1":row}))
