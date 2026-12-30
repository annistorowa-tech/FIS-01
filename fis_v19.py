"""Read-only, contemporaneous Polymarket reference for reviewed SPX pairs."""
import json
from hashlib import sha256
from datetime import datetime, timezone
from statistics import mean

SLUG = "spx-close-dec-2026"
LINK = "https://polymarket.com/event/" + SLUG
# Pin reviewed rules. Changed contracts require a fresh review.
RULE = 'f92ad479cd78859755c5a3b07f2e078e6fe8c4caa514e01f135aab0697346905'
PAIRS = {
    40831: (41130, "5c306430597a397c32b941a80eae5a92d81ed608b6a75e9d282d0193eef9d210"),
    44184: (44176, "3bac0e2044d1ecc6f7631e5d9e6f1cc941e5060347e9bd24dae8b415d276aea1"),
}
TOP = "1125404"
BAND = "1126565"


def digest(text):
    return sha256(text.encode()).hexdigest()


def snapshot(q, post, at, read, clock):
    """Call after freezing the forecast. Never backfill from later prices."""
    key = q["id"]
    if key not in PAIRS:
        return None
    try:
        if PAIRS[key] != (post, digest(q["resolution_criteria"]+"\n"+q["fine_print"])):
            return {"skip": "rules"}
        event = read("https://gamma-api.polymarket.com/events/slug/"+SLUG)
        if event["slug"] != SLUG or event["closed"] or not event["active"]:
            return {"skip": "event"}
        contracts = {str(m["id"]):m for m in event["markets"]}
        legs = []
        for mid in ([TOP, BAND] if key == 40831 else [TOP]):
            m = contracts[mid]
            if (digest(m["description"]) != RULE or m["closed"] or not m["active"]
                    or not m["acceptingOrders"] or m["endDate"] != "2026-12-31T21:00:00Z"
                    or m["groupItemTitle"] != {TOP:">$8,000",BAND:"$7,500-$8,000"}[mid]
                    or json.loads(m["outcomes"]) != ["Yes","No"]):
                return {"skip": "contract"}
            token = json.loads(m["clobTokenIds"])[0]
            if not token.isdigit():
                return {"skip": "token"}
            book = read("https://clob.polymarket.com/book?token_id="+token)
            if book["asset_id"] != token or book["market"] != m["conditionId"]:
                return {"skip": "identity"}
            stamp = datetime.fromtimestamp(int(book["timestamp"])/1000,timezone.utc)
            bid = max((float(x["price"]) for x in book["bids"] if float(x["size"])>0), default=0)
            ask = min((float(x["price"]) for x in book["asks"] if float(x["size"])>0), default=1)
            if not 0 <= bid <= ask <= 1:
                return {"skip": "spread"}
            legs.append(dict(id=mid,bid=bid,ask=ask,stamp=stamp.isoformat()))
        end = clock()
        close = datetime.fromisoformat(q["scheduled_close_time"].replace("Z","+00:00"))
        if not 0 <= (end-at).total_seconds() <= 60 or end >= min(close,datetime(2026,12,31,21,tzinfo=timezone.utc)):
            return {"skip": "late"}
        if any(not 0 <= (end-datetime.fromisoformat(x["stamp"])).total_seconds() <= 120 for x in legs):
            return {"skip": "stale"}
        low, high = (sum(x[k] for x in legs) for k in ("bid","ask"))
        if high > 1 or high-low > .05+1e-10:
            return {"skip": "spread"}
        if any(x["bid"] == 0 or x["ask"] == 1 for x in legs):
            return dict(legs=legs,received=end.isoformat(),kind="one-sided",low=low,high=high)
        return dict(legs=legs,received=end.isoformat(),probability=(low+high)/2,
                    kind="context" if key==40831 else "conditional")
    except Exception as exc:
        # A failed public quote must not discard a valid practice forecast.
        return {"skip": type(exc).__name__}


def report(rows):
    lines = ["", "## V19 · Сравнение с пазара", "",
             f"[Polymarket · S&P 500]({LINK}) · Само за нови прогнози по двата проверени въпроса за края на 2026 г.",
             "Използваме средата между офертите за покупка и продажба. Допускаме обща разлика до 5 пр. п. и котировки до 2 минути.",
             "При 7500 показваме сбора за двата горни диапазона само за контекст, защото точно 7500 се зачита различно. "
             "При 8000 сравняваме условно заради различните правила при липса на цена. Оценяваме спрямо резултата в Metaculus."]
    scores = []
    matched = skipped = 0
    for key, row in rows.items():
        ref = row.get("market_v19")
        if not ref:
            continue
        if "skip" in ref:
            skipped += 1
            continue
        if ref["kind"] == "one-sided":
            lines.append(f"- [ID {key}](https://www.metaculus.com/questions/{row['post']}/) · AI {row['p']}% · едностранни оферти · диапазон {ref['low']:.2%}–{ref['high']:.2%} · само контекст · {ref['received']}")
            skipped += 1
            continue
        p, market = row["p"]/100, ref["probability"]
        matched += 1
        context = ref["kind"] == "context"
        label = "само контекст" if context else "условно сравнение"
        lines.append(f"- [ID {key}](https://www.metaculus.com/questions/{row['post']}/) · {label} · AI {p:.1%} · пазар {market:.1%} · AI минус пазар {(p-market)*100:+.1f} пр. п. · {ref['received']}")
        if key == "44184" and ref["kind"] == "conditional" and row.get("via")=="API" and row.get("y") in ("yes","no"):
            y = int(row["y"]=="yes")
            scores.append(((p-y)**2,(market-y)**2))
    lines.extend(["", f"С двустранна котировка · {matched}. Пропуснати при проверката · {skipped}. Условно оценени · {len(scores)}."])
    if scores:
        ai, other = zip(*scores)
        lines.append(f"Условен Brier · AI {mean(ai):.4f} · пазар {mean(other):.4f}. Единичен случай не доказва предимство.")
    return lines
