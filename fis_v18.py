"""Descriptive audit of binary forecasts with verified outcomes."""
from datetime import datetime
from statistics import mean

BLOCK = 10
GAP = 10


def audit(rows):
    calls, ties, skipped = [], 0, 0
    for key, row in rows.items():
        if row.get("via") != "API" or row.get("y") not in ("yes", "no"):
            continue
        try:
            p = row["p"]
            at, close = (datetime.fromisoformat(row[k].replace("Z", "+00:00"))
                         for k in ("at", "close"))
            if (type(p) not in (int, float) or not 0 <= p <= 100
                    or at.tzinfo is None or close.tzinfo is None or at >= close):
                raise ValueError()
        except (KeyError, ValueError, TypeError, AttributeError):
            skipped += 1
            continue
        if p == 50:
            ties += 1
            continue
        correct = (p > 50) == (row["y"] == "yes")
        calls.append((at, str(key), max(p, 100-p), correct))
    return sorted(calls), ties, skipped


def gap(calls):
    return mean(confidence - 100*correct for _, _, confidence, correct in calls)


def report(rows):
    calls, ties, skipped = audit(rows)
    n = len(calls)
    lines = ["", "## V18 · Увереност и точност", "",
             f"Оценени прогнози с избрана посока · {n}. Без посока (50%) · {ties}. "
             f"Изключени заради данните или срока · {skipped}.",
             "Включваме само потвърдени от API резултати за прогнози преди затварянето."]
    if n:
        hits = sum(item[3] for item in calls)
        confidence = mean(item[2] for item in calls)
        lines.extend(["", f"Верни {hits} от {n} ({hits/n:.1%}) · средна увереност {confidence:.1f}% "
                      f"· разлика {gap(calls):+.1f} пр. п.",
                      "Увереността е вероятността за избрания от бота изход. "
                      "Положителна разлика означава повече увереност от наблюдаваната успеваемост."])
        misses = sorted((c for c in calls if not c[3]), key=lambda c: -c[2])
        if misses:
            lines.extend(["", "### Грешки с най-висока увереност", ""])
            for _, key, conf, _ in misses[:3]:
                row = rows[key]
                post = row.get("post")
                label = f"[ID {key}](https://www.metaculus.com/questions/{post}/)" if type(post) is int else f"ID {key}"
                outcome = "да" if row["y"] == "yes" else "не"
                lines.append(f"- {label} · прогноза за „да“ {row['p']}% · резултат „{outcome}“ · увереност {conf:g}%")
    lines.extend(["", "### Проверка за повтарящо се отклонение", ""])
    if n < BLOCK*2:
        lines.append(f"Остават {BLOCK*2-n} оценими прогнози до първата проверка. "
                     "Малка извадка не позволява извод за трайна грешка.")
    else:
        a, b = gap(calls[-2*BLOCK:-BLOCK]), gap(calls[-BLOCK:])
        signal = ("Възможна прекомерна увереност" if min(a,b) >= GAP else
                  "Възможна занижена увереност" if max(a,b) <= -GAP else
                  "Няма повторен сигнал по това правило")
        lines.extend([f"**{signal}** · {a:+.1f} и {b:+.1f} пр. п.",
                      f"Последните две групи по {BLOCK} оценени прогнози по време на прогнозиране. "
                      f"Прагът е {GAP} пр. п. в една и съща посока и в двете групи. "
                      "Това е ориентир за преглед. Свързани събития могат да изкривят резултата. "
                      "Вероятностите остават непроменени."])
    return lines
