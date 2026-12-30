"""Public candidate discovery only. No prices, scoring, model calls or trading."""
import json
import re
from datetime import datetime, timedelta
from urllib.parse import urlencode

GAMMA = "https://gamma-api.polymarket.com/markets?"
STOP = set("a an and are as at any be before by during end for from have in is it of on or that the this to until will with there become how what new day year january jan december dec first".split())
ALIASES = {
    r"\bu\.?s\.?a?\b|\bunited states\b": "us",
    r"\brusso\b|\brussian\b": "russia",
    r"\bukrainian\b": "ukraine",
    r"\biranian\b": "iran",
    r"\bcease[ -]fire\b": "ceasefire",
    r"\binvasion\b": "invade",
    r"\bstrike[s]?\b|\battacks\b": "attack",
    r"\bchinese\b": "china",
    r"\bnormalise\b|\bnormalization\b": "normalize",
    r"\bprime minister\b": "pm",
    r"\bchief executive officer\b": "ceo",
}


def words(title):
    title = title.lower().replace("’s","").replace("'s","")
    for pattern, replacement in ALIASES.items():
        title = re.sub(pattern,replacement,title)
    return set(re.findall("[a-z]{2,}",title)) - (STOP - {"or"})


def numbers(title):
    clean = re.sub(r"\b20\d\d\b|\b(?:jan(?:uary)?|dec(?:ember)?)\.? +\d{1,2}\b","",title.lower())
    return set(re.findall(r"\d+(?:\.\d+)?%?",clean.replace(",","")))


def stamp(s):
    return datetime.fromisoformat(s.replace("Z","+00:00"))


def market(m, now):
    if (m["active"] is not True or m["closed"] is not False or m["acceptingOrders"] is not True
            or not m.get("description") or json.loads(m["outcomes"]) != ["Yes","No"]):
        return
    end = stamp(m["endDate"])
    slug = m["events"][0]["slug"]
    if not (now < end <= now+timedelta(days=16) and re.fullmatch("[a-z0-9-]+",slug)
            and str(m["id"]).isdigit()):
        return
    return (m["question"],words(m["question"]),end,slug,str(m["id"]))


def rank(title, due, markets):
    left = words(title)
    for name,right,end,slug,mid in markets:
        if abs(end-due)>timedelta(hours=36) or numbers(title)!=numbers(name):
            continue
        common = left & right
        if len(common)<2 or not (common - {"us","uk","eu","attack","invade","war","president","trump","election","win","price"}):
            continue
        if (left ^ right) & {"not","no","never","above","below","over","under","remain","leave","without","non","or","file","filing","test","blockade","attack","invade","sever","normalize"}:
            continue
        score = 2*len(common)/(len(left)+len(right))
        if score >= .57:
            yield score,name,slug,mid,end


def conflict(a,b):
    # Reject incompatible durations, outer years and conditional agreements.
    a,b = a.lower(), b.lower()
    def days(rule):
        return set(re.findall(r"\b(\d+)\s+(?:(?:calendar|consecutive) )?days?\b",rule))
    if days(a) != days(b):
        return "различни изисквания за продължителност"
    def deadlines(rule):
        return set(re.findall(r"before (?:january 1,? )?(20[0-9]{2})",rule))
    if deadlines(a) and deadlines(b) and max(deadlines(a)) != max(deadlines(b)):
        return "различни крайни години"
    if ("conditional" in a) != ("conditional" in b):
        return "различни условия за споразумение"
    return ""


def safe(title):
    return re.sub(r"[^\w .,%?'-]", " ", title)[:155]


def discover(feed,now,read,pages=8):
    markets = {}
    rules = {}
    fetched = 0
    failed = False
    for page in range(pages):
        try:
            batch = read(GAMMA+urlencode(dict(active="true",closed="false",limit=100,offset=100*page,
                end_date_min=now.date(),end_date_max=(now+timedelta(days=17)).date(),
                order="volumeNum",ascending="false")))
            if not isinstance(batch,list):
                raise ValueError()
        except Exception:
            failed = True
            break
        for item in batch:
            try:
                entry = market(item,now)
                if entry:
                    markets[entry[4]]=entry
                    rules[entry[4]]=item["description"]
            except (TypeError,AttributeError,KeyError,ValueError,IndexError):
                continue
        fetched += len(batch)
        if len(batch)<100:
            break
    pairs, rejected = [], {}
    checked = set()
    for post in feed["results"]:
        try:
            q = post["question"]
            title = q.get("title") or post["title"]
            due = stamp(q["scheduled_resolve_time"])
            if (q["status"]!="open" or q["type"]!="binary" or not (q.get("resolution_criteria") or post.get("resolution_criteria"))
                    or not now < stamp(q["scheduled_close_time"]) <= due <= now+timedelta(days=14)
                    or type(post["id"]) is not int or q["id"] in checked or q["id"] in (40831,44184)):
                continue
            checked.add(q["id"])
            for score,name,slug,mid,end in rank(title,due,markets.values()):
                reason = conflict(q.get("resolution_criteria") or post["resolution_criteria"],rules[mid])
                if reason:
                    rejected[post["id"],mid] = reason
                    continue
                pairs.append((score,post["id"],title,name,slug,mid,end,due))
        except (KeyError,ValueError,TypeError,AttributeError):
            continue
    chosen, used, ids = [],set(),set()
    for score,pid,title,name,slug,mid,end,due in sorted(pairs,reverse=True):
        if pid in used or mid in ids:
            continue
        used.add(pid)
        ids.add(mid)
        chosen.append(f"- [{safe(title)}](https://www.metaculus.com/questions/{pid}/) · {due.date()} ↔ [{safe(name)}](https://polymarket.com/event/{slug}) · {end.date()} · ID {mid}")
    status = "Заявка прекъсна. Частични данни." if failed else "Ограничена извадка."
    return ["","## V20 · Нови кандидати за сравнение","",
            f"{now.date()} UTC · {len(checked)} въпроса · {len(markets)} уникални допустими пазара от {fetched} записа · {len(chosen)} кандидата. {status}",
            "Датите са планираното решение в Metaculus и краят на пазара в Polymarket. Сходни заглавия и близки дати не гарантират еднакви правила. До 10 предложения, без участие в оценките.", "", *chosen[:10],
            f"Отсяти по правила · {len(rejected)}",
            *[f"- [Metaculus {pid}](https://www.metaculus.com/questions/{pid}/) ↔ [Пазар {mid}](https://polymarket.com/event/{markets[mid][3]}) · {reason}" for (pid,mid),reason in list(rejected.items())[:10]]]
