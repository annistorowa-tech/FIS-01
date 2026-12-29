"""Reliability of validated replies, never predictive accuracy."""
import json
import re
from pathlib import Path

CATALOG = "https://openrouter.ai/api/v1/models"
PREFERRED = ["google/gemma-4-31b-it:free", "nvidia/nemotron-3.5-super-vl:free",
             "google/gemma-4-26b-a4b-it:free", "z-ai/glm-5.3:free"]
STATE = Path(".fis-metrics/v13.json")


def allowed(m):
    try:
        price = m["pricing"]
        return (re.fullmatch(r"[a-z0-9._-]+/[a-z0-9._-]+:free",m["id"])
                and m["context_length"] >= 16000
                and "response_format" in m["supported_parameters"]
                and all(float(price.get(k, 0 if k=="request" else -1)) == 0
                        for k in ("prompt","completion","request")))
    except (TypeError,KeyError,ValueError):
        return False


class Reliability:
    def __init__(self, path=STATE, baseline=None):
        self.path = path
        self.data = json.loads(path.read_text()) if path.exists() else dict(models=baseline or {}, consecutive=[])
        self.models = self.data["models"]
        self.series = self.data["consecutive"]
        self.pool = {}
        self.failed = set()
        self.used = []
        self.before = {k:list(v) for k,v in self.models.items()}

    def load(self, api):
        self.pool = {m["id"]:m for m in api(CATALOG)["data"] if allowed(m)}
        if not self.pool:
            raise RuntimeError("No compatible free models")

    def rank(self, key):
        good,total = self.models.get(key,(0,0))
        priority = PREFERRED.index(key) if key in PREFERRED else len(PREFERRED)
        return (key in self.failed, key in self.used, -(good+1)/(total+2), priority, key)

    def choose(self, previous=None):
        keys = set(self.pool) - {previous}
        if not keys:
            return None
        return min(keys,key=self.rank)

    def prepare(self, key, body):
        spec = self.pool[key]
        if not allowed(spec) or key != spec["id"]:
            raise ValueError("Invalid model")
        body.update(model=key, response_format={"type":"json_object"},
                    provider={"max_price":{"prompt":0,"completion":0,"request":0}})
        if "reasoning" in spec["supported_parameters"]:
            body["reasoning"] = {"effort":"minimal","exclude":True}
        self.models.setdefault(key,[0,0])[1] += 1
        self.failed.add(key)

    def success(self,key):
        self.models[key][0] += 1
        self.failed.discard(key)
        self.used.append(key)

    def finish(self,qid,ok):
        if not ok:
            self.series.clear()
        elif qid not in self.series:
            self.series.append(qid)
        self.used.clear()
        self.path.parent.mkdir(parents=True,exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data,sort_keys=True))
        tmp.replace(self.path)

    def summary(self):
        yield f"V13 streak {len(self.series)}/5 · distinct validated questions · no submission"
        for key in sorted(self.pool):
            good,total = self.models.get(key,[0,0])
            if total and self.before.get(key)!=[good,total]:
                yield f"MODEL {key} · valid replies {good}/{total}"


def upstream_limit(error):
    """Retry only an explicit upstream 429, never a general or ambiguous quota."""
    if error.code != 429:
        return False
    try:
        detail = json.loads(error.read(16384))["error"]
        provider = detail["metadata"]["provider_name"]
        msg = detail["message"].lower()
        raw = str(detail["metadata"].get("raw","")).lower()
        if any(s in msg+" "+raw for s in ("daily","per-day","per-min","account","quota","credits")):
            return False
        return bool(provider and provider.lower() != "openrouter" and
                    ("rate-limited upstream" in raw or "rate-limited upstream" in msg))
    except (ValueError,TypeError,KeyError,AttributeError,OSError):
        return False

def live_tracker():
    # Aggregate accepted replies / requests in GitHub runs 52546122685 and 52546316148.
    # No complete forecast was validated. Cache loss returns to this baseline.
    return Reliability(baseline={
        "google/gemma-4-31b-it:free": [0,2],
        "google/gemma-4-26b-a4b-it:free": [0,1],
        "nvidia/nemotron-3.5-super-vl:free": [1,1],
        "z-ai/glm-5.3:free": [0,1],
    })
