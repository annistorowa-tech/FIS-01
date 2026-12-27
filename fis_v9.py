"""Read-only tournament monitor and offline draft engine. No submission transport."""
import argparse
import json
import math
import os
import sqlite3
from collections import Counter
from datetime import datetime, timezone, timedelta
from urllib.parse import urlencode
from urllib.request import Request, urlopen

EVENTS = ("minibench", "spring-futureeval-2027")
TYPES = ("binary", "multiple_choice", "numeric", "discrete")
MARGIN = timedelta(minutes=10)


def utc():
    return datetime.now(timezone.utc)


def number(x):
    if type(x) not in (int, float) or not math.isfinite(x):
        raise ValueError("finite number required")
    return x


def eligible(q, now):
    if q.get("status") != "open" or q.get("type") not in TYPES:
        return False
    try:
        close = datetime.fromisoformat(q["scheduled_close_time"].replace("Z", "+00:00"))
        return close > now + MARGIN and type(q["id"]) is int and q["id"] > 0
    except (AttributeError, KeyError, TypeError, ValueError):
        return False


def fetch(event, offset):
    if event not in EVENTS:
        raise ValueError("unexpected project")
    params = urlencode(dict(tournaments=event, statuses="open", offset=offset,
                            forecast_type=",".join(TYPES), limit=50))
    req = Request("https://www.metaculus.com/api/posts/?" + params, method="GET",
                  headers={"User-Agent": "FIS-01/9 (github.com/annistorowa-tech/FIS-01)"})
    with urlopen(req, timeout=20) as response:
        return json.load(response)["results"]


def monitor(event, reader=fetch, clock=utc):
    seen = set()
    counts = Counter()
    for offset in range(0, 500, 50):
        posts = reader(event, offset)
        for post in posts:
            q = post.get("question") or {}
            if not q:
                counts["unsupported"] += 1
                continue
            if type(q.get("id")) is not int or q["id"] in seen:
                continue
            seen.add(q["id"])
            counts[q["type"] if eligible(q, clock()) else "excluded"] += 1
        if len(posts) < 50:
            return dict(counts)
    raise RuntimeError("listing exceeded page limit")


def distribution(q, values):
    """Piecewise-linear CDF through 10/25/50/75/90 percentiles on the API grid."""
    scale = q["scaling"]
    lo, hi = number(scale["range_min"]), number(scale["range_max"])
    n = scale["inbound_outcome_count"] if q["type"] == "discrete" else 200
    if not lo < hi or type(n) is not int or not 1 <= n <= 10000:
        raise ValueError("invalid grid")
    if not isinstance(values, list) or len(values) != 5:
        raise ValueError("five quantiles required")
    knots = list(map(number, values))
    if any(a >= b for a,b in zip(knots,knots[1:])):
        raise ValueError("non-increasing quantiles")
    left, right = q["open_lower_bound"], q["open_upper_bound"]
    if type(left) is not bool or type(right) is not bool:
        raise ValueError("missing boundary flags")
    if (not left and knots[0] <= lo) or (not right and knots[-1] >= hi):
        raise ValueError("quantile outside closed bounds")
    width = max(hi-lo, knots[-1]-knots[0])
    xs = [min(lo,knots[0])-width if left else lo, *knots,
          max(hi,knots[-1])+width if right else hi]
    ys = [0,.10,.25,.50,.75,.90,1]
    z = scale.get("zero_point")
    if z is not None and lo <= number(z) <= hi:
        raise ValueError("invalid logarithmic scale")
    def cdf(i):
        t = i/n
        x = lo+(hi-lo)*t if z is None else z+(lo-z)*((hi-z)/(lo-z))**t
        x = lo if i==0 else hi if i==n else x
        j = next(k for k in range(1,len(xs)) if x <= xs[k])
        return ys[j-1]+(ys[j]-ys[j-1])*(x-xs[j-1])/(xs[j]-xs[j-1])
    curve = [number(cdf(i)) for i in range(n+1)]
    if not 0 <= curve[0] < curve[-1] <= 1 or any(
            not 0 < b-a <= 40/n for a,b in zip(curve,curve[1:])):
        raise ValueError("invalid or concentrated CDF")
    return curve


def draft(post, answer):
    q = post["question"]
    kind = q["type"]
    value = answer["forecast"]
    why = answer["rationale"]
    if not isinstance(why,str) or not why.strip():
        raise ValueError("rationale required")
    payload = dict(question=q["id"], source="api", probability_yes=None,
                   probability_yes_per_category=None, continuous_cdf=None)
    if kind == "binary":
        if not .01 <= number(value) <= .99:
            raise ValueError("probability required")
        payload["probability_yes"] = value
        display = f"YES {value:.2%}"
    elif kind == "multiple_choice":
        options = q["options"]
        if not isinstance(value,dict) or set(value)!=set(options) or len(value)!=len(options):
            raise ValueError("option mismatch")
        if not all(0<number(v)<1 for v in value.values()) or not math.isclose(sum(value.values()),1,abs_tol=1e-8):
            raise ValueError("invalid probabilities")
        payload["probability_yes_per_category"] = value
        display = ", ".join(f"{key} {value[key]:.2%}" for key in options)
    elif kind in ("numeric","discrete"):
        payload["continuous_cdf"] = distribution(q,value)
        display = "Quantiles 10/25/50/75/90%: "+json.dumps(value)
    else:
        raise ValueError("unsupported format")
    return dict(prediction=payload, comment=dict(on_post=post["id"], is_private=True,
                included_forecast=True, parent=None, text=display+"\n\n"+why.strip()))


def rehearse(posts, predict, db, clock=utc):
    """Only for offline examples. Persist drafts locally, never send them."""
    db.execute("CREATE TABLE IF NOT EXISTS drafts (qid INTEGER PRIMARY KEY, body TEXT)")
    stats = Counter()
    for post in posts:
        q = post.get("question") or {}
        if not eligible(q,clock()):
            stats["excluded"] += 1
            continue
        if db.execute("SELECT 1 FROM drafts WHERE qid=?", (q["id"],)).fetchone():
            stats["duplicate"] += 1
            continue
        try:
            result = draft(post,predict(q))
            if not eligible(q,clock()):
                stats["expired"] += 1
                continue
            with db:
                changed = db.execute("INSERT OR IGNORE INTO drafts VALUES (?,?)",
                                     (q["id"],json.dumps(result,allow_nan=False))).rowcount
            stats["prepared" if changed else "duplicate"] += 1
        except (ValueError,TypeError,KeyError,ArithmeticError,TimeoutError):
            stats["invalid"] += 1
    return dict(stats)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--monitor", action="store_true", required=True)
    parser.parse_args()
    errors = 0
    for event in EVENTS:
        try:
            counts = monitor(event)
            line = f"{event}: {counts or 'no open questions'}"
        except Exception as exc:
            errors += 1
            line = f"{event}: {type(exc).__name__} {getattr(exc,'code','')}"
        print(line)
        if os.getenv("GITHUB_STEP_SUMMARY"):
            with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as summary:
                print("-",line,file=summary)
    if errors:
        raise SystemExit("Check unavailable feeds")
