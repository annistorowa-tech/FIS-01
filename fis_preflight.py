"""Offline FutureEval readiness exercise. No secrets, network or forecast execution."""
import ast
import json
import re
from pathlib import Path
from textwrap import dedent

ROOT = Path(__file__).resolve().parent
WORKFLOW = ROOT / ".github/workflows/fis-forecast-v1.yml"


def coverage(interval, reserve=0, window=180):
    """Count minute offsets for which the next poll leaves enough time."""
    if interval < 1 or reserve < 0:
        raise ValueError("Invalid timing")
    return sum(wait + reserve < window for wait in range(interval)) / interval


def inspect_practice(text):
    # Fail closed if a refactor makes the assumptions behind the simulation stale.
    cron = re.search(r"cron: '([0-9]+) ([0-9]+) [*] [*] [*]'", text)
    if not cron or text.count('cron:') != 1 or 'timezone: Europe/Sofia' not in text:
        raise ValueError("Review schedule assumptions")
    source = dedent(text.split("        run: |\n", 1)[1])
    tree = ast.parse(source)
    limit = re.search(r"call_limit = (\d+) if daily", source)
    target = re.search(r"return max\(0,(\d+)-sum", source)
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call)
             and isinstance(n.func, ast.Name) and n.func.id == "ask"]
    required = ('forecast_type=binary', 'tournaments=bot-testing-area',
                'https://www.metaculus.com/api/posts/', 'preferred.endswith(":free")')
    if not limit or not target or not calls or not all(k in source for k in required):
        raise ValueError("Review practice workflow")
    return int(target[1]), int(limit[1]), len(calls)


def summary(workflow, rows):
    target, limit, calls = inspect_practice(workflow)
    official = sum(r.get("via")=="API" and r.get("y") in ("yes","no")
                   for r in rows.values())
    print("V8 | OFFLINE | official submission not enabled")
    print(f"Practice history: {len(rows)}, official outcomes: {official}")
    print(f"Daily target: {target}, AI cap: {limit}, first-pass AI calls per question: {calls}")
    for interval in [1440,60,30]:
        print(f"Poll every {interval} min: {coverage(interval):.1%} detected, "
              f"{coverage(interval,30):.1%} with >30 min remaining")
    for batch in [5,10]:
        print(f"{batch} simultaneous questions: {batch*calls} first-pass calls, "
              f"at most {min(target,limit//calls,batch)} complete first-pass sets under practice caps")
    print(f"60 questions: {60*calls} calls if all use the same path once, excluding retries")


if __name__ == "__main__":
    summary(WORKFLOW.read_text(), json.loads((ROOT / "data/fis-v3.json").read_text()))
