"""Frozen historical comparisons. No network, model calls or submission path."""
from datetime import datetime
import json
from pathlib import Path
from statistics import mean

# One observation per election. A statewide popular-vote plurality counts,
# unlike an individual district or a faithless elector. DC is excluded.
SOURCE = "https://www.presidency.ucsb.edu/statistics/elections/"
WINNERS = {
    1964: (), 1968: ("AL", "AR", "GA", "LA", "MS"),
    1972: (), 1976: (), 1980: (), 1984: (), 1988: (), 1992: (),
    1996: (), 2000: (), 2004: (), 2008: (), 2012: (), 2016: (),
    2020: (), 2024: (),
}
TARGET = "Will anyone other than the Democratic or Republican nominee win a state in the 2028 US presidential election?"
CASES = {
    "47482": dict(post=47236, title=TARGET, frozen="2026-12-30T08:54:00+00:00",
                  observations=[(year, bool(states), SOURCE+str(year)) for year, states in WINNERS.items()])
}


def estimate(history, before, minimum=10):
    """Beta(1/2,1/2) posterior predictive probability from earlier binary events."""
    seen = set()
    outcomes = []
    for year, outcome, link in history:
        if year >= before:
            continue
        if year in seen or type(outcome) is not bool or not link.startswith("https://"):
            raise ValueError("Invalid reference observation")
        seen.add(year)
        outcomes.append(outcome)
    n = len(outcomes)
    if n < minimum:
        return None
    yes = sum(outcomes)
    return dict(n=n, yes=yes, rate=yes/n, probability=(yes+.5)/(n+1))


def evaluate(rows):
    estimates, pairs = {}, []
    for key, case in CASES.items():
        row = rows.get(key)
        if not row or row.get("post")!=case["post"] or row.get("title")!=case["title"]:
            continue
        try:
            close = datetime.fromisoformat(row["close"].replace("Z","+00:00"))
            ai_at = datetime.fromisoformat(row["at"].replace("Z","+00:00"))
            frozen = datetime.fromisoformat(case["frozen"])
            if max(ai_at,frozen)>=close or row.get("y")=="void":
                continue
        except (KeyError,AttributeError,TypeError,ValueError):
            continue
        value = estimate(case["observations"],min(ai_at.year,frozen.year))
        if not value:
            continue
        estimates[key] = value
        if row.get("via")=="API" and row.get("y") in ("yes","no"):
            p = row.get("p")
            if type(p) in (float,int) and 0<=p<=100:
                y = int(row["y"]=="yes")
                pairs.append(((p/100-y)**2,(value["probability"]-y)**2))
    return estimates, pairs


def report(rows):
    estimates, pairs = evaluate(rows)
    lines = ["", "## V16 · Историческа база за сравнение", "",
             f"Покритие {len(estimates)} от {len(rows)} архивирани въпроса. Без подходяща история не задаваме процент.", ""]
    if "47482" in estimates:
        value = estimates["47482"]
        lines += ["### САЩ · Президентски избори през 2028 г.", "",
                  "Ще спечели ли поне един щат кандидат извън двете основни партийни номинации?", "",
                  "| Метод | Вероятност за „да“ |", "|---|---:|",
                  f"| [Архивирана AI оценка](https://www.metaculus.com/questions/47236/) | {rows['47482']['p']}% |",
                  f"| Наблюдавана честота · {value['yes']} от {value['n']} | {value['rate']:.2%} |",
                  f"| Статистическа оценка · 1964–2024 г. | {value['probability']:.2%} |",
                  f"| Чувствителност · само последните 10 избора | {estimate(CASES['47482']['observations'][-10:],2026)['probability']:.2%} |", "",
                  "През 1968 г. Джордж Уолъс печели пет щата. Броим изборите веднъж, независимо от броя спечелени щати. Изключваме отделни райони, Вашингтон, окръг Колумбия, и индивидуални електорски гласове.", "",
                  "При малка извадка използваме (брой „да“ + 0,5) / (брой избори + 1). Периодът и методът са избрани след AI оценката. Сравнението е описателно. Моделът не отчита кандидати, кампании или промени в изборните правила.", "",
                  "Щатски резултати от American Presidency Project, UC Santa Barbara", "",
                  " · ".join(f"[{year}]({SOURCE}{year})" for year in WINNERS), ""]
    if pairs:
        ai, base = zip(*pairs)
        lines.append(f"Потвърдени двойки {len(pairs)} · Brier за AI {mean(ai):.4f} · Brier за историческата база {mean(base):.4f}. По-ниската стойност е по-добра.")
    else:
        lines.append("Все още няма общ въпрос с потвърден резултат за сравнение по Brier.")
    return lines


if __name__=="__main__":
    rows = json.loads((Path(__file__).parent/"data/fis-v3.json").read_text())
    print("\n".join(report(rows)))
