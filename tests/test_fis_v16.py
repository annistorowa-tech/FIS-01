import unittest
from fis_v16 import CASES, estimate, evaluate, report, TARGET
from fis_v10_analysis import engine


class Historical(unittest.TestCase):
    def setUp(self):
        self.row=dict(post=47236,title=TARGET,at="2026-12-26T10:00:00Z",
                      close="2028-12-31T06:00:00Z",p=5)
        self.rows={"47482": self.row}
        self.h=CASES["47482"]["observations"]

    def test_rate(self):
        value=estimate(self.h,2026)
        self.assertEqual(value["n"],16)
        self.assertEqual(value["yes"],1)
        self.assertAlmostEqual(value["probability"],1.5/17)
        self.assertAlmostEqual(estimate(self.h[-10:],2026)["probability"],.5/11)

    def test_ignore_future(self):
        self.assertEqual(estimate(self.h,2026),estimate(self.h+[(2026,True,"https://example.org")],2026))
        self.assertIsNone(estimate(self.h[:9],2026))

    def test_invalid(self):
        for extra in [self.h[0],(2025,None,"https://example.org"),(2025,False,"")]:
            with self.assertRaises(ValueError):
                estimate(self.h+[extra],2026)

    def test_mismatch_and_late(self):
        for kw in [dict(post=3),dict(title="Other"),dict(close="2026-12-27T00:00:00Z"),dict(y="void")]:
            self.assertEqual(evaluate({"47482":dict(self.row,**kw)}),({},[]))

    def test_paired(self):
        self.assertFalse(evaluate(self.rows)[1])
        self.row.update(via="manual",y="yes")
        self.assertFalse(evaluate(self.rows)[1])
        self.row.update(via="API")
        ai,base=evaluate(self.rows)[1][0]
        self.assertAlmostEqual(ai,.95**2)
        self.assertAlmostEqual(base,(1-1.5/17)**2)
        self.row.update(y="no")
        self.assertAlmostEqual(evaluate(self.rows)[1][0][0],.05**2)

    def test_dashboard(self):
        self.assertIn("8.82%",engine()["dashboard"]({**self.rows,"4":dict(self.row)}))
        self.assertIn("0 от 0"," ".join(report({})))
