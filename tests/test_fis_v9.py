import sqlite3
import unittest
from datetime import datetime, timezone, timedelta
from unittest.mock import patch, MagicMock

from fis_v9 import draft, eligible, fetch, monitor, rehearse

NOW = datetime(2026,12,27,tzinfo=timezone.utc)
def post(i,kind="binary",minutes=100):
    return dict(id=100+i,question=dict(id=i,status="open",type=kind,
        scheduled_close_time=(NOW+timedelta(minutes=minutes)).isoformat(),
        options=["red","blue"],scaling=dict(range_min=0,range_max=100,
        inbound_outcome_count=10),open_lower_bound=False,open_upper_bound=False))

def answer(value):
    return dict(forecast=value,rationale="Synthetic test only")


class V9(unittest.TestCase):
    def test_batch_and_restart(self):
        items=[post(i,k) for i,k in enumerate(["binary","multiple_choice","numeric","discrete"],1)]
        def predict(q):
            return answer({1:.32,2:{"red":.6,"blue":.4},3:[10,25,50,75,90],4:[5,15,50,70,95]}[q["id"]])
        db=sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        self.assertEqual(rehearse(items,predict,db,lambda:NOW),{"prepared":4})
        self.assertEqual(rehearse(items,self.fail,db,lambda:NOW),{"duplicate":4})
        for item in items:
            out=draft(item,predict(item["question"]))
            self.assertTrue(out["comment"]["is_private"])
            self.assertEqual(out["comment"]["on_post"],item["id"])
            self.assertEqual(out["prediction"]["question"],item["question"]["id"])
            curve=out["prediction"]["continuous_cdf"]
            if curve:
                self.assertEqual(len(curve),201 if item["question"]["id"]==3 else 11)
                self.assertEqual((curve[0],curve[-1]),(0,1))
                self.assertTrue(all(b>a for a,b in zip(curve,curve[1:])))

    def test_bad_values(self):
        for kind,bad in [("binary",True),("binary",float("nan")),("binary",45),
                         ("numeric",[1,2,2,4,5]),("multiple_choice",{"red":1}),
                         ("multiple_choice",{"red":.7,"blue":.6})]:
            with self.assertRaises(ValueError):
                draft(post(1,kind),answer(bad))

    def test_open_log_grid(self):
        item=post(1,"numeric")
        item["question"]["scaling"]["zero_point"]=-100
        item["question"].update(open_lower_bound=True,open_upper_bound=True)
        curve=draft(item,answer([-5,30,50,80,120]))["prediction"]["continuous_cdf"]
        self.assertTrue(0<curve[0]<curve[-1]<1)

    def test_deadlines_and_errors(self):
        self.assertFalse(eligible(post(1,minutes=10)["question"],NOW))
        clock=iter([NOW,NOW+timedelta(hours=2),NOW,NOW,NOW])
        db=sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        stats=rehearse([post(1),post(2),post(3)],lambda q:answer(.6 if q["id"]!=2 else 123),db,lambda:next(clock))
        self.assertEqual(stats,dict(expired=1,invalid=1,prepared=1))

    def test_read_only(self):
        fake=MagicMock()
        fake.return_value.__enter__.return_value.read.return_value=b'{"results":[]}'
        with patch("fis_v9.urlopen",fake):
            self.assertEqual(monitor("minibench"),{})
        req=fake.call_args.args[0]
        self.assertEqual(req.get_method(),"GET")
        self.assertIsNone(req.data)
        self.assertIsNone(req.get_header("Authorization"))

    def test_pagination(self):
        pages=[[post(i) for i in range(1,51)],[post(1),post(51,"numeric"),post(52,minutes=1)]]
        self.assertEqual(monitor("minibench",lambda e,i:pages[i//50],lambda:NOW),
                         dict(binary=50,numeric=1,excluded=1))

    def test_practice_only_and_quota(self):
        import io
        import json
        from fis_v9_practice import practice, AREA, ROUTER
        requests=[]
        def opener(req,timeout):
            requests.append(req)
            if req.full_url==AREA:
                self.assertEqual(req.get_method(),"GET")
                self.assertIsNone(req.get_header("Authorization"))
                items=[post(i) for i in range(1,7)]
                for item in items:
                    item["question"]["scheduled_close_time"]="2099-01-01T00:00:00Z"
                data={"results":items}
            else:
                self.assertEqual(req.full_url,ROUTER)
                self.assertEqual(json.loads(req.data)["model"],"openrouter/free")
                data={"choices":[{"message":{"content":json.dumps(answer(.48))}}]}
            return io.BytesIO(json.dumps(data).encode())
        db=sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        self.assertEqual(practice(db,"mock",opener)[1],4)
        counts,calls=practice(db,"mock",opener)
        self.assertEqual((counts["duplicate"],calls),(4,2))
