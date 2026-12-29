"""Public tournament diagnostics only. No credentials, models or submissions."""
import os
from collections import Counter
from datetime import datetime, date
from zoneinfo import ZoneInfo
from fis_v9 import EVENTS, TYPES, MARGIN, eligible, utc, draft, number
from urllib.parse import urlencode
from urllib.request import Request, urlopen
import json


def read(event, offset):
    if event not in EVENTS:
        raise ValueError("unknown event")
    params = urlencode(dict(tournaments=event, statuses="open", offset=offset,
                            include_description="true", limit=50))
    req = Request("https://www.metaculus.com/api/posts/?" + params,
                  headers={"User-Agent": "FIS-01/11 (github.com/annistorowa-tech/FIS-01)"})
    with urlopen(req, timeout=15) as response:
        return json.load(response)["results"]


def check_format(post):
    """Probe the serializer with synthetic values. Discard the packet immediately."""
    q = post["question"]
    if type(post["id"]) is not int or post["id"] <= 0 or not (q.get("title") or "").strip():
        raise ValueError("missing post or title")
    if q["type"] == "binary":
        value = .5
    elif q["type"] == "multiple_choice":
        options = q["options"]
        if not isinstance(options, list) or len(options) < 2:
            raise ValueError("missing options")
        value = {key: 1/len(options) for key in options}
    else:
        s = q["scaling"]
        a, b = number(s["range_min"]), number(s["range_max"])
        z = s.get("zero_point")
        value = [a+(b-a)*t if z is None else z+(a-z)*((b-z)/(a-z))**t
                 for t in (.1,.25,.5,.75,.9)]
    result = draft(post, dict(forecast=value, rationale="Schema check only"))
    if result["comment"]["is_private"] is not True:
        raise ValueError("private comment required")


def scan(event, reader=read, clock=utc):
    now = clock()
    seen, counts, ends = set(), Counter(), []
    for offset in range(0,500,50):
        page = reader(event, offset)
        if not isinstance(page, list):
            raise ValueError("invalid feed")
        for post in page:
            q = post.get("question") if isinstance(post,dict) else None
            if not isinstance(q,dict) or q.get("type") not in TYPES:
                counts["unsupported"] += 1
                continue
            if not eligible(q,now):
                counts["excluded"] += 1
                continue
            if q["id"] in seen:
                counts["duplicate"] += 1
                continue
            seen.add(q["id"])
            counts[q["type"]] += 1
            close = datetime.fromisoformat(q["scheduled_close_time"].replace("Z","+00:00"))
            ends.append(close-MARGIN)
            try:
                check_format(post)
                counts["checked"] += 1
            except (KeyError, ValueError, TypeError, ArithmeticError, AttributeError):
                counts["invalid"] += 1
        if len(page) < 50:
            break
    else:
        raise RuntimeError("incomplete scan")
    first = min(ends) if ends else None
    return counts, first, int((first-now).total_seconds()//60) if first else None


def preseason(event, now):
    # Calendar notice only. Never infer permission to submit from public listings.
    return (event == "spring-futureeval-2027" and
            now.astimezone(ZoneInfo("Europe/Sofia")).date() < date(2027,1,25))


def main():
    lines = ["## FIS-01 V11 · Само наблюдение",
             "Подаването е изключено. Пробните стойности проверяват само формата.",
             "V10 анализира конкретен тренировъчен въпрос. Турнирният анализ и защитата срещу повторно подаване предстоят.",
             "Статусът на основния бот и правото на награда не са проверени.", ""]
    failures = 0
    for event in EVENTS:
        lines.append("### " + event)
        if preseason(event, utc()):
            lines.append("Преди обявения старт на 25.01.2027 г. Данните са само за проверка на формата.")
        try:
            counts, first, minutes = scan(event)
        except Exception as exc:
            failures += 1
            lines.append("Недостъпни данни · " + type(exc).__name__)
            continue
        lines.append(" · ".join(f"{key} {counts[key]}" for key in TYPES))
        lines.append(" · ".join(f"{key} {counts[key]}" for key in
                                ("checked","invalid","unsupported","excluded","duplicate")))
        if first and not preseason(event, utc()):
            local = first.astimezone(ZoneInfo("Europe/Sofia"))
            lines.append(f"Първи вътрешен срок {local:%d.%m.%Y %H:%M} София · {minutes} мин. с оставен резерв от 10 мин.")
        elif not first:
            lines.append("Няма подходящи отворени въпроси.")
        failures += counts["invalid"]
    report = "\n\n".join(lines)
    print(report)
    if os.getenv("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"],"a") as out:
            print(report,file=out)
    if failures:
        raise SystemExit("Check feed or format")


if __name__ == "__main__":
    main()
