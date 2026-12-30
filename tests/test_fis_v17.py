import unittest
from datetime import datetime,timezone,timedelta,date
from decimal import Decimal
from unittest.mock import Mock
from fis_v17 import select,historical,comparison

NOW=datetime(2026,12,30,10,tzinfo=timezone.utc)
POINTS=[(date(2026,12,29)-timedelta(days=i),Decimal(7500)) for i in range(1100,-1,-1)]


def candidate(i,days=2,minutes=180):
    title,rule={
        40831:("Will the S&P 500 close above 7,500 at the end of 2026?","close greater than 7500"),
        44184:("Will the S&P 500 close at or above 8000 on December 31, 2026?","8000.00 or higher"),
        40777:("Will the composition of the US Supreme Court change in 2026?","leaves office or number of seats"),
    }.get(i,("Another question","Official source"))
    due=NOW+timedelta(days=days)
    q=dict(id=i,title=title,resolution_criteria=rule,scheduled_close_time=(NOW+timedelta(minutes=minutes)).isoformat(),
           scheduled_resolve_time=due.isoformat())
    return due,dict(id=i+2),q,"public-practice"


class Selection(unittest.TestCase):
    def test_priority(self):
        loader=Mock(return_value=POINTS)
        chosen=select([candidate(1,1),candidate(40777),candidate(40831),candidate(44184)],{},NOW,loader)
        self.assertEqual([x[2]["id"] for x in chosen],[40831,40777,1])
        loader.assert_called_once()
        self.assertNotIn("probability",chosen[1][-1])

    def test_archive(self):
        rows={"3":{},"44184":{"title":candidate(44184)[2]["title"]}}
        self.assertEqual(select([candidate(3),candidate(40831)],rows,NOW),[])

    def test_deadlines(self):
        items=[candidate(1,15),candidate(2,1,35),candidate(3,14),candidate(4,1,36)]
        self.assertEqual([x[2]["id"] for x in select(items,{},NOW)],[4,3])

    def test_boundaries(self):
        self.assertEqual(historical(POINTS,NOW,7500,False)["hits"],0)
        self.assertEqual(historical(POINTS,NOW,7500,True)["hits"],550)
        self.assertIsNone(historical(POINTS[:-1],NOW,7500,True))
        self.assertIsNone(historical(POINTS[:30],NOW,7500,True))
        self.assertIsNone(historical(POINTS,NOW+timedelta(days=2),7500,True))

    def test_no_future(self):
        more=POINTS+[(date(2026,12,30),Decimal(9000))]
        self.assertEqual(historical(POINTS,NOW,7500,True),historical(more,NOW,7500,True))

    def test_network_failure(self):
        chosen=select([candidate(40831)],{},NOW,Mock(side_effect=TimeoutError))
        self.assertIsNone(chosen[0][-1])

    def test_scoring(self):
        row=dict(historical_v17={"probability":.2},p=30,y="yes",via="manual")
        self.assertFalse(comparison({"a":row}))
        row["via"]="API"
        self.assertIn("0.6400",comparison({"a":row})[-1])
