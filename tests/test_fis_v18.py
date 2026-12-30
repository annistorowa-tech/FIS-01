import unittest
from fis_v18 import audit, report, gap
from fis_v10_analysis import engine


def row(p=90, y="yes", **kw):
    return dict(dict(p=p, y=y, via="API", at="2026-12-01T10:00:00Z",
                     close="2026-12-02T10:00:00Z", post=123), **kw)


def render(values):
    return "\n".join(report({str(i): v for i, v in enumerate(values)}))


class Accuracy(unittest.TestCase):
    def test_only_confirmed(self):
        msg = render([row(via="manual"), row(y="void"), row(y=None)])
        self.assertIn("Остават 20 ", msg)
        self.assertNotIn("Верни", msg)

    def test_ties_and_errors(self):
        cases = [row(50), row(101), row(False), row(float("nan")),
                 row(at="2026-12-02T12:00:00+02:00"), row(close=None)]
        self.assertEqual(audit(dict(enumerate(cases))), ([], 1, 5))

    def test_both_directions(self):
        items = [row(90), row(10,"no"), row(20), row(70,"no")]
        self.assertEqual(gap(audit(dict(enumerate(items)))[0]), 32.5)
        msg = render(items)
        self.assertIn("Верни 2 от 4", msg)
        self.assertLess(msg.index("ID 2"), msg.index("ID 3"))

    def test_minimum(self):
        self.assertIn("Остават 1 ", render([row()]*19))
        self.assertIn("занижена увереност", render([row()]*20))
        self.assertIn("прекомерна увереност", render([row(10)]*20))

    def test_chronological(self):
        early = row(10, at="2026-11-29T10:00:00Z")
        self.assertIn("Няма повторен", render([early, row()]*10))
        self.assertIn("занижена увереност", render([row()]*20 + [early]*10))

    def test_dashboard(self):
        result = engine()["dashboard"]({"1":row(95,"no",title="Test")})
        self.assertIn("Верни 0 от 1", result)
        self.assertIn("Brier 0.9025", result)
