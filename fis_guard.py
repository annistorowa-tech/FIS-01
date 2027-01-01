"""Conservative screening for V7 practice only. No network or credentials."""
import re
from datetime import datetime, timedelta, timezone

UTC = timezone.utc
MONTHS = "January February March April May June July August September October November December".split()
MONTH = "(?:"+"|".join(m[:3]+"(?:"+m[3:]+")?" for m in MONTHS)+")"
DATE = rf"(?P<month>{MONTH})\.?\s+(?P<day>\d{{1,2}})(?:st|nd|rd|th)?,?\s+(?P<year>20\d{{2}})"
ENDS = re.compile(rf"\b(?P<prep>before|by|on|through|until|as of)\s+(?:the end of\s+)?(?:{DATE}|(?P<iso>20\d{{2}}-\d\d-\d\d))\b",re.I)
YEAR = re.compile(r"\b(before|during|in|by|through|until|at the end of|by the end of|for the year)\s+(20\d{2})\b(?![-.,]\d|[-–/]\d|\s*%)",re.I)


def cutoff(q):
    """UTC screening boundary, not a reconstruction of the official outcome."""
    def stamp(s):
        t = datetime.fromisoformat(s.replace("Z","+00:00"))
        if t.tzinfo is None:
            raise ValueError("Missing timezone")
        return t.astimezone(UTC)
    limits = [stamp(q["scheduled_close_time"])]
    if q.get("actual_close_time"):
        limits.append(stamp(q["actual_close_time"]))
    title = " ".join(q["title"].split())
    # Only use deadline-like clauses from the criteria, not historical background.
    clauses = [title]
    for key in ("resolution_criteria","fine_print"):
        for sentence in re.split(r"(?<=[.!?])\s+|\n",q.get(key) or ""):
            if re.search(r"\b(deadline|must (?:occur|happen|be announced)|resolves? (?:to )?yes if|cutoff)\b",sentence,re.I):
                clauses.append(sentence)
    for clause in clauses:
        for m in ENDS.finditer(clause):
            if m["iso"]:
                t = datetime.fromisoformat(m["iso"]).replace(tzinfo=UTC)
            else:
                month = next(i for i,s in enumerate(MONTHS,1) if s.lower().startswith(m["month"].lower()))
                t = datetime(int(m["year"]),month,int(m["day"]),tzinfo=UTC)
            limits.append(t if m["prep"].lower()=="before" else t+timedelta(days=1))
        for m in YEAR.finditer(clause):
            if re.match(r"\s+(?:ends?|or later|or after|or beyond)\b",clause[m.end():],re.I):
                continue
            limits.append(datetime(int(m[2])+int(m[1].lower()!="before"),1,1,tzinfo=UTC))
    # Attribute-year questions with no later year in the title ("any 2026 ...").
    years = set(re.findall(r"\b20\d{2}\b",title))
    if len(years)==1 and re.search(r"\b(?:any|a|an|the|will)\s+20\d{2}\s+[a-z]",title,re.I):
        limits.append(datetime(int(next(iter(years)))+1,1,1,tzinfo=UTC))
    return min(limits)


def publisher(host):
    host = host.lower().strip(".")
    parts = host.split(".")
    if len(parts)<2 or not all(parts):
        return ""
    if host in ("bbc.co.uk","bbc.com") or host.endswith((".bbc.com",".bbc.co.uk")):
        return "bbc.com"
    n = 3 if len(parts[-1])==2 and parts[-2] in {"co","com","org","net","gov","ac"} else 2
    return ".".join(parts[-n:]) if len(parts)>=n else ""


def has_context(title,summary):
    # A copied headline or a few extra words is not a substantive abstract.
    tokens = lambda s: set(re.findall(r"[a-z]{3,}",s.lower()))
    return len(summary.strip())>=80 and len(tokens(summary)-tokens(title))>=7


def ready(index):
    pubs = {publisher(x["publisher"]) for x in index.values() if x.get("publisher")}
    return len(pubs-{""})>=2 and any(x.get("kind")=="summary" and x.get("publisher") for x in index.values())


def screen(estimates,evidence):
    if len(estimates)!=3:
        return "липсва критичен преглед"
    models = [x["model"].lower().strip().removesuffix(":free") for x in estimates]
    if any(x in ("?","","openrouter/free") for x in models) or models[0]==models[1]:
        return "непотвърдени различни модели A/B"
    index, refs = evidence["index"], evidence["references"]
    if len(refs)!=3 or any(r["unknown"] or not r["cited"] for r in refs):
        return "липсващ или непознат цитат"
    by_role = [{k:index[k] for k in r["cited"] if k in index and index[k].get("publisher")} for r in refs]
    if not all(any(v["kind"]=="summary" for v in group.values()) for group in by_role):
        return "нужно е цитирано резюме от всеки участник"
    if not ready({**by_role[0],**by_role[1]}):
        return "нужни са два цитирани новинарски издателя от A и B"
    if abs(estimates[0]["p"]-estimates[1]["p"])>=20:
        if models[2] in models[:2] or not ready(by_role[2]):
            return "силно разногласие без отделен модел и два източника за прегледа"
    return None


def recheck(q,post_id,post,at):
    """Confirm identity, rules if provided, status and deadline at decision time."""
    fresh = post.get("question") or {}
    if (post.get("id")!=post_id or fresh.get("id")!=q["id"] or
            fresh.get("status")!="open" or fresh.get("type")!="binary" or
            fresh.get("resolution") is not None or not fresh.get("scheduled_close_time")):
        return False
    for field in ("title","resolution_criteria","fine_print"):
        value = fresh.get(field) or post.get(field)
        if value and " ".join(value.split())!=" ".join((q.get(field) or "").split()):
            return False
    return at < min(cutoff(q),cutoff({**q,**fresh,"title":q["title"]}))
