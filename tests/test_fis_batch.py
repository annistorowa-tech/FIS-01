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
        functions = script.split("\ntry:\n    file = api(read_url)", 1)[0]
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



class HistoryTests(unittest.TestCase):
    def setUp(self):
        import tempfile
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = patch.dict(os.environ, GITHUB_REPOSITORY="offline/test",
                         GITHUB_REF_NAME="offline", COUNT="3", RESULT="",
                         GITHUB_STEP_SUMMARY=str(Path(tmp.name) / "summary"))
        env.start()
        self.addCleanup(env.stop)
        path = Path(__file__).resolve().parents[1] / ".github/workflows/fis-forecast-v1.yml"
        script = dedent(path.read_text().split("        run: |\n", 1)[1])
        self.start, self.batch = script.split("\ntry:\n    file = api(read_url)", 1)
        self.batch = "try:\n    file = api(read_url)" + self.batch
        self.history = []
        self.visited = []
        self.resolutions = {}

    def service(self, url, body=None):
        import base64
        from urllib.error import HTTPError
        if body:
            self.assertTrue(url.endswith("/contents/data/fis-v3.json"))
            self.assertEqual(body["branch"], "offline")
            self.assertEqual(body.get("sha"), str(len(self.history)) if self.history else None)
            self.history.append(json.loads(base64.b64decode(body["content"])))
            return {"content": {"sha": str(len(self.history))}}
        if "api.github.com" in url:
            self.assertTrue(url.endswith("?ref=offline"))
            if not self.history:
                raise HTTPError(url, 404, "", {}, None)
            content = base64.b64encode(json.dumps(self.history[-1]).encode()).decode()
            return {"content": content, "sha": str(len(self.history))}
        if "posts/?" in url:
            return {"results": [
                dict(id=i, question=dict(id=i, status="open", type="binary",
                     title="Example", resolution_criteria="Test", scheduled_close_time=
                     f"2099-01-0{i}T00:00:00Z")) for i in [3, 1, 1, 2, 4]]}
        i = int(url.split("/")[-2])
        return {"question": dict(id=i, status="resolved" if i in self.resolutions else "open",
                                 resolution=self.resolutions.get(i))}

    def run_batch(self, fail=None):
        def forecast(q):
            i = q["id"]
            self.visited.append(i)
            if i == fail:
                raise ValueError("unusable")
            return [dict(p=p, model="offline", why="test") for p in (20, 40)], {"W1": "test"}
        scope = {}
        exec(self.start, scope)
        scope.update(api=self.service, forecast=forecast)
        exec(self.batch, scope)
        return scope

    def test_checkpoints_deduplication_and_scoring(self):
        self.run_batch()
        self.assertEqual([len(x) for x in self.history], [1, 2, 3])
        self.assertEqual(self.visited, [1, 2, 3])
        self.run_batch()
        self.assertEqual(self.visited, [1, 2, 3, 4])
        self.resolutions = {1: "yes", 2: "no", 3: "annulled"}
        os.environ["COUNT"] = "0"
        result = self.run_batch()
        self.assertAlmostEqual(sum(result["scores"]) / 2, 0.29)
        self.assertEqual(len(result["scores"]), 2)
        self.assertEqual(self.history[-1]["3"]["y"], "void")
        self.run_batch()
        self.assertEqual(len(self.history), 5)
        self.assertEqual(self.visited, [1, 2, 3, 4])

    def test_backup_question_after_failed_forecast(self):
        self.run_batch(fail=2)
        self.assertEqual(set(self.history[-1]), {"1", "3", "4"})

    def test_public_supplement_does_not_repeat_test_area(self):
        service = self.service

        def limited(url, body=None):
            data = service(url, body)
            if "tournaments=" in url:
                data["results"] = data["results"][:1]
            return data

        self.service = limited
        self.run_batch()
        self.assertEqual(self.visited, [3, 1, 2])
        self.assertEqual(self.history[-1]["3"]["pool"], "bot-testing-area")
        self.assertEqual(self.history[-1]["1"]["pool"], "public-practice")
