"""Generate private previews only. No Metaculus or GitHub credentials needed."""
import os
from statistics import median, mean
from textwrap import dedent
from urllib.request import build_opener

from fis_v9 import draft, eligible, utc
from fis_v10 import ROOT, API, AREA, POST, QID, NoRedirect, json


def engine():
    # Share the trusted checked-out V7 implementation without executing its ledger job.
    path = ROOT / ".github/workflows/fis-forecast-v1.yml"
    source = dedent(path.read_text().split("        run: |\n", 1)[1])
    definitions, boundary, _ = source.partition("\ntry:\n    file = api(read_url)")
    if not boundary:
        raise RuntimeError("Review V7 entry point")
    os.environ.setdefault("GITHUB_REPOSITORY", "annistorowa-tech/FIS-01")
    scope = {}
    exec(compile(definitions, str(path), "exec"), scope)
    scope["env"] = {"AI": os.getenv("AI", "")}
    scope["urlopen"] = build_opener(NoRedirect).open
    scope["call_limit"] = 12
    return scope


def combine(post, estimates, sources, v7):
    q = post["question"]
    if not eligible(q, utc()) or len(estimates) != 3:
        raise ValueError("Need an open question, two analysts and review")
    refs, values = [], []
    for item in estimates:
        why = item["why"]
        ref = v7["audit"](dict(why=why), sources)
        if ref["unknown"] or not ref["cited"]:
            raise ValueError("Missing or unknown source")
        refs.append(ref)
        value = item["p"]/100 if q["type"] == "binary" else item["forecast"]
        draft(post, dict(forecast=value, rationale=why))
        values.append(value)
    evidence = dict(references=refs, index=sources)
    if v7["quality"](evidence) not in v7["ACCEPT"]:
        raise ValueError("Insufficient evidence")
    if q["type"] == "binary":
        result = median(values)
    elif q["type"] == "multiple_choice":
        result = {k: mean(v[k] for v in values) for k in q["options"]}
    else:
        result = list(map(median, zip(*values)))
    ids = sorted({key for ref in refs for key in ref["cited"]})
    rationale = "\n".join([ref["why"] for ref in refs] +
                          [f'[{key}] {sources[key]["url"]}' for key in ids])
    return draft(post, dict(forecast=result, rationale=rationale))


def analyze(post, v7):
    q = post["question"]
    if (post["id"], q["id"], q["type"]) != (POST, QID, "binary") or not eligible(q, utc()):
        raise ValueError("Practice target unavailable")
    estimates, sources = v7["forecast"](q)
    return combine(post, estimates, sources, v7)


if __name__ == "__main__":
    try:
        with build_opener(NoRedirect).open(API + AREA, timeout=30) as reply:
            posts = json.load(reply)["results"]
        target = next(p for p in posts if p["id"] == POST)
        preview = analyze(target, engine())
        print("Free preview validated, no submission")
    except Exception as exc:
        raise SystemExit("Preview stopped: " + type(exc).__name__) from None
