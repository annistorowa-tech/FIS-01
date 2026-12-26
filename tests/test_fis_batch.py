"""Offline regression tests. Run with python -m unittest discover -s tests."""
import json
import os
from pathlib import Path
from textwrap import dedent
import unittest
from unittest.mock import patch


class BatchTests(unittest.TestCase):
    def setUp(self):
        path = Path(__file__).resolve().parents[1] / ".github/workflows/fis-forecast-v1.yml"
        script = dedent(path.read_text().split("        run: |\n", 1)[1])
        functions = script.split("\ntry:\n    file = api(gh)", 1)[0]
        self.bot = {}
        with patch.dict(os.environ, GITHUB_REPOSITORY="offline/test"):
            exec(compile(functions, str(path), "exec"), self.bot)
        self.bot["api"] = self.fake_api
        self.bot["research"] = lambda term, sources: sources.update(W1="test")
        self.replies = iter([])
        self.sleep = patch("time.sleep")
        self.sleep.start()
        self.addCleanup(self.sleep.stop)

    def fake_api(self, url, body=None):
        if url.endswith("/models"):
            return {"data": []}
        self.assertEqual(url, self.bot["router"])
        self.assertEqual(body["model"], "openrouter/free")
        return {"choices": [{"message": {"content": next(self.replies)}}]}

    def test_bad_content_then_valid_fenced_json(self):
        self.replies = iter([None, '{"p":20,"why":null}', '```json\n{"p":20,"why":"ok"}\n```'])
        self.assertEqual(self.bot["ask"]("test", {}, "A")["p"], 20)
        self.assertEqual(self.bot["calls"], 3)

    def test_invalid_probability_never_becomes_a_forecast(self):
        self.replies = iter(json.dumps({"p": p, "why": "ok"}) for p in (True, -3, 110))
        with self.assertRaises(self.bot["InvalidReply"]):
            self.bot["ask"]("test", {}, "A")

    def test_missing_review_keeps_only_two_estimates(self):
        self.replies = iter(['{"query":"test"}', '{"p":20,"why":"ok"}',
                             '{"p":50,"why":"ok"}', None, "", "invalid"])
        estimates, _ = self.bot["forecast"]({"title": "test"})
        self.assertEqual([x["p"] for x in estimates], [20, 50])

    def test_brier(self):
        self.assertAlmostEqual(self.bot["score"](30, "yes"), 0.49)
        self.assertAlmostEqual(self.bot["score"](30, "no"), 0.09)

    def test_throttled_free_provider_retries_once_on_free_router(self):
        from urllib.error import HTTPError
        from unittest.mock import Mock
        api = Mock(side_effect=[
            HTTPError("offline", 429, "", {"Retry-After": "6"}, None),
            {"choices": [{"message": {"content": '{"p":24,"why":"ok"}'}}]},
        ])
        self.bot["api"] = api
        result = self.bot["ask"]("test", {}, "B", "example/model:free")
        self.assertEqual(result["p"], 24)
        self.assertEqual(api.call_args.args[1]["model"], "openrouter/free")
        self.assertEqual(api.call_count, 2)
