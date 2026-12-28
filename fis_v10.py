"""Read-only verification of the single archived training submission."""
import json
import os
import statistics
from pathlib import Path
from urllib.request import Request, build_opener, HTTPRedirectHandler
from urllib.error import HTTPError

from fis_v9 import draft, eligible, utc

ROOT = Path(__file__).resolve().parent
API = "https://www.metaculus.com/api/"
AREA = "posts/?tournaments=bot-testing-area&statuses=open&include_description=true&limit=50"
POST, QID = 47236, 47482
DETAIL = f"posts/{POST}/"



class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def request(path):
    if path not in (AREA, DETAIL):
        raise ValueError("Unexpected endpoint")
    req = Request(API + path, headers={"Authorization": "Token " + os.environ["MC"]})
    with build_opener(NoRedirect).open(req, timeout=30) as reply:
        return json.load(reply)


def prior(q):
    history = q.get("my_forecasts")
    if history is None and "my_forecasts" in q:
        return False
    if isinstance(history,dict) and ("latest" in history or "history" in history):
        return bool(history.get("latest") or history.get("history"))
    if isinstance(history,list):
        return bool(history)
    raise RuntimeError("Cannot establish previous forecast status")


def fixed_draft(post):
    q = post["question"]
    row = json.loads((ROOT/"data/fis-v3.json").read_text())[str(QID)]
    if not (post["id"]==POST==row["post"] and q["id"]==QID and q["type"]=="binary"
            and q["title"]==row["title"] and row["pool"]=="bot-testing-area"
            and row["p"]==statistics.median(row["abc"])==5 and eligible(q,utc())):
        raise ValueError("Training target mismatch or deadline")
    return draft(post,dict(forecast=row["p"]/100,rationale=(
        "FIS-01 training transport test only. Archived 2026-12-26 practice forecast. "
        "Median of 5%, 10% and 5%. No new analysis. Not a tournament entry.")))


def rehearsal(api=request):
    area = api(AREA)["results"]
    if not any(p.get("id")==POST and (p.get("question") or {}).get("id")==QID for p in area):
        raise ValueError("Missing practice membership")
    post = api(DETAIL)
    fixed_draft(post)
    if not prior(post["question"]):
        raise RuntimeError("Training forecast missing")
    print("TRAINING existing forecast confirmed, read only")


if __name__=="__main__":
    try:
        rehearsal()
    except HTTPError as e:
        raise SystemExit(f"TRAINING stopped: HTTP {e.code}") from None
    except Exception as e:
        raise SystemExit("TRAINING stopped: "+type(e).__name__) from None
