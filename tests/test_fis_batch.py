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
        self.original_recent = self.bot["recent"]
        self.bot["recent"] = lambda *args: None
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



    def test_news_window_topic_duplicates_and_publisher_limit(self):
        from datetime import timedelta
        sources = {}
        stamp = self.bot["now"]()
        def add(i,title,days=0):
            self.bot["add_news"](sources,"Will London transit reopen?", title,
                f"https://example.org/{i}","https://www.example.org",stamp-timedelta(days=days))
        add(1,"London transit reopening")
        add(2,"London transit reopening!")
        add(3,"London transit update",31)
        add(4,"London transit future",-1)
        add(5,"Unrelated story")
        self.assertEqual(len(sources),1)
        add(6,"London transit disruption")
        add(7,"London transit alternatives")
        self.assertEqual(len(sources),2)

    def test_feed_labels_and_citation_scope(self):
        from email.utils import format_datetime
        stamp = format_datetime(self.bot["now"]())
        feed = f"""<rss><channel><item><title>London transit closed - News</title>
            <source url="https://example.org">News</source>
            <link>https://news.google.com/test</link><pubDate>{stamp}</pubDate>
            <description>untrusted text</description></item></channel></rss>"""
        sources = {}
        self.bot["read_feed"](feed.encode(),"London transit",sources,True)
        self.assertEqual(sources["N1"]["kind"], "headline")
        self.assertEqual(sources["N1"]["publisher"], "example.org")
        a = self.bot["audit"](dict(why="See [N1] [W22]",model="a",p=10),sources)
        sources["W22"] = dict(kind="background")
        b = self.bot["audit"](dict(why="[W22]",model="b",p=60),sources)
        result = self.bot["evidence_report"]([a,b],sources)
        self.assertEqual(a["unknown"], ["W22"])
        self.assertEqual(b["cited"], ["W22"])
        self.assertIn("Само заглавия на новини", result["warnings"])
        self.assertIn("Непознати цитати", result["warnings"])
        self.assertNotIn("text",result["index"]["N1"])

    def test_unavailable_feeds_do_not_invent_sources(self):
        from unittest.mock import Mock
        self.bot["api"] = Mock(side_effect=TimeoutError)
        sources = {}
        self.original_recent("London transit","London transit",sources)
        self.assertEqual(sources,{})
        with self.assertRaises(ValueError):
            self.bot["read_feed"](b"<!ENTITY fake>","London",sources)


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
        if "/data/performance.md" in url:
            if body:
                self.saved = {"content":body["content"],"sha":"report"}
            if not hasattr(self,"saved"):
                raise HTTPError(url,404,"",{},None)
            return self.saved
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
            return [dict(p=p, model=str(p), why="test", cited=["N1"], unknown=[])
                    for p in (20, 40)], {"N1": dict(kind="summary", publisher="example.org",
                                                    url="https://example.org")}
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


    def test_paired_model_scores_and_bins(self):
        scope = {}
        exec(self.start, scope)
        def row(p, y, model, via="API"):
            return dict(p=p, y=y, via=via, models=[model,"other"], abc=[p-10,p+10],
                        post=1, title="Election")
        rows = {"1":row(20,"yes","one"),"2":row(80,"no","two"),
                "3":row(50,"yes","one","manual"),"4":row(40,"void","two")}
        groups,counts,bins,pending,void,manual = scope["performance"](rows)
        self.assertEqual((len(groups["Общо"]),len(pending),void,manual),(2,1,1,1))
        self.assertEqual(sorted(bins),[1,4])
        self.assertAlmostEqual(scope["stats"](groups["A / one"])[3],.81-.64)
        self.assertAlmostEqual(scope["stats"](groups["A / two"])[3],.49-.64)
        self.assertIn("0.6400",scope["dashboard"](rows))

    def test_manual_replaced_by_official_and_report_reused(self):
        self.run_batch()
        self.history[-1]["1"].update(y="no",via="manual")
        self.resolutions={1:"yes"}
        os.environ["COUNT"]="0"
        state=self.run_batch()
        self.assertEqual(self.history[-1]["1"]["via"],"API")
        self.assertAlmostEqual(state["scores"][0],.49)
        self.assertIn("Калибрация",state["markdown"])
        first=self.saved
        self.run_batch()
        self.assertIs(first,self.saved)

    def test_schedule_repeat_and_next_day(self):
        os.environ.update(DAILY="true", COUNT="", RESULT="ignore")
        state = self.run_batch()
        self.assertEqual(self.visited,[1,2])
        self.assertEqual(state["call_limit"],16)
        self.assertEqual(self.run_batch()["new"],0)
        self.assertEqual(len(self.history),2)
        for row in self.history[-1].values():
            row["daily_date"]="2000-01-01"
        self.run_batch()
        self.assertEqual(self.visited,[1,2,3,4])

    def test_daily_partial_recovery_and_score_only(self):
        os.environ.update(DAILY="true", COUNT="")
        self.run_batch()
        self.history.pop()
        self.resolutions={1:"yes"}
        state=self.run_batch()
        self.assertEqual(state["new"],1)
        self.assertEqual(state["rows"]["1"]["via"],"API")
        self.resolutions[2]="no"
        state=self.run_batch()
        self.assertEqual(len(state["scores"]),2)
        self.assertEqual(state["new"],0)

    def test_quality_rules(self):
        scope = {}
        exec(self.start, scope)
        quality = scope["quality"]
        index = {"N1":dict(kind="headline",publisher="a"),
                 "N2":dict(kind="headline",publisher="b"),"W1":dict(kind="background")}
        ev = dict(index=index,references=[dict(cited=["N1"],unknown=[]),
                                          dict(cited=["N2"],unknown=[])])
        self.assertNotIn(quality(ev),scope["ACCEPT"])
        ev["references"][1]["cited"].append("W1")
        self.assertIn(quality(ev),scope["ACCEPT"])
        ev["references"][0]["unknown"].append("N3")
        self.assertNotIn(quality(ev),scope["ACCEPT"])

    def test_shadow_pair_scope_bounds_and_bias(self):
        scope = {}
        exec(self.start, scope)
        f = scope["shadow"]
        pair = ["a","b"]
        rows = {i:dict(models=pair,abc=[95,5],title="Election" if i<20 else "Trade",
                       y="yes",via="API") for i in range(30)}
        def trial():
            return f(rows,"Election",pair,[90,10])
        for via in ["manual","missing"]:
            rows[29]["via"]=via
            self.assertEqual(trial()["status"],"waiting")
        rows[29]["via"]="API"
        rows[29]["y"]="void"
        self.assertEqual(trial()["n"],29)
        rows[29]["y"]="yes"
        self.assertEqual(f(rows,"Election",pair[::-1],[10,90])["n"],0)
        self.assertEqual(f(rows,"Election",["a","a"],[90,10])["status"],"no_pair")
        self.assertEqual(trial()["scope"],"Политика")
        self.assertEqual(trial()["n"],20)
        self.assertEqual(trial()["weight_a"],.65)
        self.assertEqual(trial()["offsets"],[2,5])
        self.assertEqual(f(rows,"Trade",pair,[90,10])["scope"],"Общо")
        self.assertEqual(f(rows,"Trade",pair,[99,99])["p"],99)

    def test_abstain_without_writing_or_inventing_scores(self):
        from unittest.mock import patch
        scope = {}
        exec(self.start, scope)
        weak = [dict(p=50,model="a",why="no evidence",cited=[]) for _ in range(2)]
        scope.update(api=self.service,forecast=lambda q:(weak,{}))
        exec(self.batch,scope)
        self.assertEqual(scope["rejected"],4)
        self.assertFalse(self.history)
        self.assertFalse(scope["scores"])
