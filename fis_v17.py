"""Short-horizon practice selection and historical comparisons, no posting."""
import csv
import io
from datetime import datetime, timedelta, date
from decimal import Decimal
from urllib.request import urlopen
from zoneinfo import ZoneInfo

FRED = "https://fred.stlouisfed.org/graph/fredgraph.csv?id=SP500"
COURT = "https://www.supremecourt.gov/about/members_text.aspx"
SEATS = "https://www.supremecourt.gov/about/faq_general.aspx"
# Official departures, 2000 through 2025, excluding appointments.
DEPARTURES = (2005, 2006, 2009, 2010, 2016, 2018, 2020, 2022)
HORIZON = timedelta(days=14)
BUFFER = timedelta(minutes=35)
NY = ZoneInfo("America/New_York")


def prices():
    with urlopen(FRED,timeout=15) as result:
        stream = io.StringIO(result.read(500000).decode("utf-8-sig"))
    points = []
    for row in csv.DictReader(stream):
        if row["SP500"] in ("","."):
            continue
        d, price = date.fromisoformat(row["observation_date"]), Decimal(row["SP500"])
        if not price.is_finite() or price<=0 or (points and d<=points[-1][0]):
            raise ValueError("Invalid daily series")
        points.append((d,price))
    return points


def historical(points,now,threshold,inclusive):
    # Fixed year-end calendar. Only the last two regular sessions of 2026.
    local = now.astimezone(NY)
    if local.date() not in (date(2026,12,30),date(2026,12,31)) or local.hour>=16:
        return None
    latest = local.date()-timedelta(days=1)
    data = [(d,x) for d,x in points if d<=latest]
    if len(data)<1001 or data[-1][0]!=latest:
        return None
    lag = 2 if local.day==30 else 1
    end = data[-1][1]
    matches = 0
    # Non-overlapping windows anchored on the most recent close.
    n = 0
    for i in range(len(data)-1,lag-1,-lag):
        d,p = data[i]
        start,base = data[i-lag]
        if (d-start).days>lag+4:
            continue
        n+=1
        matches+=int(end*p >= threshold*base if inclusive else end*p > threshold*base)
    if n<500:
        return None
    return dict(n=n,hits=matches,sessions=lag,asof=latest.isoformat(),
                probability=(matches+.5)/(n+1),source=FRED)


def family(q):
    title = q.get("title","").lower()
    if "s&p 500" in title and ("end of 2026" in title or "december 31, 2026" in title):
        return "sp500-2026"
    if "openai" in title and "ipo" in title:
        return "openai-ipo"
    return "q"+str(q["id"])


def market(q):
    text = (q["title"]+" "+q["resolution_criteria"]).lower().replace(",","").replace(chr(92),"")
    if family(q)!="sp500-2026" or "s&p 500" not in text or "clos" not in text:
        return None
    if q["id"]==40831 and "above 7500" in text and "greater than 7500" in text:
        return 7500,False
    if q["id"]==44184 and "at or above 8000" in text and "8000.00 or higher" in text:
        return 8000,True
    return None


def select(candidates,rows,now,loader=prices):
    seen = {family(dict(id=k,title=v.get("title",""))) for k,v in rows.items()}
    ranked, points = [], None
    for due,post,q,pool in candidates:
        try:
            close = datetime.fromisoformat(q["scheduled_close_time"].replace("Z","+00:00"))
            if not (now+BUFFER < close <= due <= now+HORIZON):
                continue
            if (not q.get("scheduled_resolve_time") or not q.get("resolution_criteria")
                    or str(q["id"]) in rows or family(q) in seen):
                continue
        except (ValueError,TypeError,KeyError,AttributeError):
            continue
        ref = None
        match = market(q)
        if match:
            if points is None:
                try:
                    points=loader()
                except (OSError,ValueError,KeyError,ArithmeticError,csv.Error,TypeError):
                    points=[]
            ref=historical(points,now,*match)
        elif q["id"]==40777 and "supreme court" in q["title"].lower() and all(
                s in q["resolution_criteria"].lower() for s in ("leaves office","number of seats")):
            # Annual frequencies are context only with just days left.
            ref=dict(n=26,hits=len(set(DEPARTURES)),source=COURT,seat_source=SEATS)
        priority = 0 if ref and "probability" in ref else 1 if ref else 2
        ranked.append(((priority,due,close,q["id"]), (due,post,q,pool), ref))
    result=[]
    for _,candidate,ref in sorted(ranked,key=lambda x:x[0]):
        name=family(candidate[2])
        if name in seen:
            continue
        seen.add(name)
        result.append((*candidate,ref))
    return result


def describe(ref):
    if not ref:
        return "Без съпоставима история · резервен въпрос"
    if "probability" not in ref:
        return f"Само контекст · {ref['hits']} от {ref['n']} пълни години · [Състав]({COURT}) · [Брой места]({SEATS})"
    return (f"Историческа оценка {ref['probability']:.2%} · {ref['hits']} от {ref['n']} периода "
            f"по {ref['sessions']} борсови сесии · [FRED]({FRED}) към {ref['asof']}")


def comparison(rows):
    pairs=[]
    for row in rows.values():
        ref=row.get("historical_v17") or {}
        if "probability" in ref and row.get("via")=="API" and row.get("y") in ("yes","no"):
            y=int(row["y"]=="yes")
            pairs.append(((row["p"]/100-y)**2,(ref["probability"]-y)**2))
    if not pairs:
        return []
    ai,base=zip(*pairs)
    return ["",f"V17 · {len(pairs)} потвърдени двойки · Brier за AI {sum(ai)/len(ai):.4f} · историческа оценка {sum(base)/len(base):.4f}"]
