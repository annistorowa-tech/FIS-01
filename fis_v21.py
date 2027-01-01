"""One daily paper observation. Public GETs only, no wallet or order API."""
from datetime import datetime, date, timezone, timedelta
from hashlib import sha256
import json
from statistics import mean
from math import isfinite

START, LAST = date(2026,12,30), date(2027,1,14)
RULE = "1c27bfa87e1c4896178339e781cc68a24f145471680748e7228d8eb84b533e39"
GAMMA = "https://gamma-api.polymarket.com/"
BOOK = "https://clob.polymarket.com/book?token_id="
BARS = "https://data-api.binance.vision/api/v3/klines?symbol=BTCUSDT&interval="
UTC = timezone.utc


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def rule(m):
    return sha256(m["description"].encode()).hexdigest()


def estimate(bars, spot, strike, now, end):
    # Rolling historical moves. Adjacent samples overlap.
    n_hours = round((end-now).total_seconds()/3600)
    require(timedelta(hours=1)<=end-now<=timedelta(days=1),"horizon")
    require(0<strike<1e10,"strike")
    data = [(int(x[6]),float(x[4])) for x in bars if int(x[6]) < now.timestamp()*1000]
    require(len(data)>=900 and 0 <= now.timestamp()*1000-data[-1][0] <= 3600000,"history")
    require(all(b[0]-a[0]==3600000 for a,b in zip(data,data[1:])), "gap")
    require(all(0<x<1e10 for _,x in data) and 0<spot<1e10, "price")
    hits = sum(spot*b[1] > strike*a[1] for a,b in zip(data,data[n_hours:]))
    n = len(data)-n_hours
    return dict(p=(hits+.5)/(n+1),n=n,hits=hits,hours=n_hours,spot=spot,strike=strike,
                history_end=data[-1][0])


def quote(m, row, read, clock):
    tokens = json.loads(m["clobTokenIds"])
    require(len(tokens)==2 and len(set(tokens))==2 and all(t.isdigit() for t in tokens),"token")
    books = [read(BOOK+t) for t in tokens]
    at = clock()
    require(0 <= (at-datetime.fromisoformat(row["at"])).total_seconds() <= 60 and
            at < datetime.fromisoformat(row["end"]),"late")
    require(0<=row["p"]<=1,"probability")
    prices = []
    for t,b in zip(tokens,books):
        require(b["asset_id"]==t and b["market"]==row["condition"],"identity")
        require(0 <= at.timestamp()-int(b["timestamp"])/1000 <= 120,"stale")
        for level in b["bids"]+b["asks"]:
            size,price = float(level["size"]),float(level["price"])
            require(isfinite(size) and size>=0 and 0<price<1,"invalid level")
        bid = max((float(x["price"]) for x in b["bids"] if float(x["size"])>0),default=0)
        ask = min((float(x["price"]) for x in b["asks"] if float(x["size"])>0),default=1)
        require(0<bid<=ask<1 and ask-bid<=.05000001,"spread")
        prices.append([bid,ask])
    require(abs(sum(sum(x) for x in prices)/2-1)<=.01,"inconsistent")
    require(sum(pair[0] for pair in prices)<=1.00000001 and
            sum(pair[1] for pair in prices)>=.99999999,"inconsistent")
    result = dict(mid=mean(prices[0]),books=prices,received=at.isoformat(),side=None)
    schedule = m.get("feeSchedule") or {}
    if m.get("feesEnabled") is False:
        rate = 0
    elif m.get("feesEnabled") is True and schedule.get("exponent")==1:
        rate = float(schedule["rate"])
        require(0<=rate<=1,"fee")
    else:
        return dict(result,skip="fee")
    for i,prob in enumerate((row["p"],1-row["p"])):
        ask = prices[i][1]
        fee = rate*ask*(1-ask)
        if prob-ask-fee >= .05 and any(float(x["price"])==ask and float(x["size"])>=1 for x in books[i]["asks"]):
            result.update(side=("Yes","No")[i],ask=ask,fee=fee,cost=ask+fee)
            break
    return result


def observe(read,clock):
    now = clock()
    day = now.date()
    end = now.replace(hour=17,minute=0,second=0,microsecond=0)
    require(START<=day<LAST and now+timedelta(hours=1)<=end,"window")
    slug = f"bitcoin-above-on-{day.strftime('%B').lower()}-{day.day}-{day.year}"
    event = read(GAMMA+"events/slug/"+slug)
    require(event["slug"]==slug and not event["closed"] and event["active"],"event")
    bars = read(BARS+"1h&limit=1000")
    minutes = read(BARS+"1m&limit=3")
    now = clock()
    ts,x = max((int(b[6]),float(b[4])) for b in minutes if int(b[6])<now.timestamp()*1000)
    require(now.timestamp()*1000-ts<=90000,"spot")
    choices = {}
    for m in event["markets"]:
        if m["closed"] or not m["active"] or not m["acceptingOrders"] or rule(m)!=RULE:
            continue
        if datetime.fromisoformat(m["endDate"].replace("Z","+00:00"))!=end or json.loads(m["outcomes"])!=["Yes","No"]:
            continue
        raw = m["groupItemTitle"].replace(",","")
        if not raw.isdigit(): continue
        k = int(raw)
        if m["question"]==f"Will the price of Bitcoin be above ${k:,} on {day.strftime('%B')} {day.day}?":
            require(k not in choices,"duplicate strike")
            choices[k]=m
    require(choices,"rules")
    strike = min(choices,key=lambda k:(abs(k-x),k))
    m = choices[strike]
    row = estimate(bars,x,strike,now,end)
    row.update(at=clock().isoformat(),end=end.isoformat(),slug=slug,spot_time=ts,
               id=str(m["id"]),condition=m["conditionId"])
    require(row["id"].isdigit(),"id")
    try:
        row.update(quote(m,row,read,clock))
    except Exception as exc:
        row["skip"]=str(exc) if type(exc) is ValueError and str(exc) in ("token","late","identity","stale","spread","inconsistent","fee") else "unavailable"
    return row


def settle(row,m,read):
    require(str(m["id"])==row["id"] and m["conditionId"]==row["condition"] and rule(m)==RULE,"changed")
    if m.get("closed") is not True or m.get("umaResolutionStatus") not in (None,"","resolved"):
        return
    require(json.loads(m["outcomes"])==["Yes","No"],"order")
    final=list(map(float,json.loads(m["outcomePrices"])))
    if final in ([1,0],[0,1]):
        result="Yes" if final[0] else "No"
        book=read("https://clob.polymarket.com/markets/"+row["condition"])
        require(book["closed"] is True and book["condition_id"]==row["condition"],"market")
        require([t["outcome"] for t in book["tokens"] if t["winner"] is True]==[result],"winner")
        row["result"]=result
    elif final==[.5,.5]:
        row["result"]="void"


def run(rows,read,clock,scheduled):
    now=clock()
    for row in rows.values():
        if row.get("result") is not None: continue
        try:
            if datetime.fromisoformat(row["end"])<=now and row["id"].isdigit():
                settle(row,read(GAMMA+"markets/"+row["id"]),read)
        except Exception as e:
            print("V21 resolution pending",type(e).__name__)
    day=now.date().isoformat()
    if scheduled and START<=now.date()<LAST and day not in rows:
        try:
            rows[day]=observe(read,clock)
        except Exception as e:
            print("V21 observation unavailable",type(e).__name__)
            return "Пропуснато наблюдение за "+day+" · липсват проверени данни или срокът е изтекъл."
    return ""


def report(rows, now, note=""):
    paired, pnl, capital, details = [], [], 0, []
    pending = 0
    overdue = 0
    for key,r in sorted(rows.items(),reverse=True):
        outcome=r.get("result")
        if outcome is None:
            pending+=1
            if datetime.fromisoformat(r["end"])<=now:
                overdue+=1
        if outcome in ("Yes","No") and "mid" in r:
            y=int(outcome=="Yes")
            paired.append(((r["p"]-y)**2,(r["mid"]-y)**2))
            if r.get("side"):
                pnl.append(int(outcome==r["side"])-r["cost"])
                capital+=r["cost"]
        market = f"{r['mid']:.2%}" if "mid" in r else "—"
        side = r.get("side") or ("без данни" if r.get("skip") else "пропуск")
        details.append(f"| [{key}](https://polymarket.com/event/{r['slug']}) | {r['strike']:,} | {r['p']:.2%} | {market} | {side} | {outcome or 'очаква се'} |")
    stage="Край на наблюденията" if now.date()>=LAST else "В ход"
    lines=["","## V21 · Виртуален пилот BTC/USDT","",
           f"{stage} · {now.date()} UTC · наблюдения {len(rows)} · нерешени {pending} · оценени двойки {len(paired)}",
           "До 13 януари 2027 г. по един дневен праг близо до текущата цена. От 14 януари само проверка на резултатите.",
           "Моделът използва припокриващи се исторически движения от Binance за оставащото време, закръглено до час. Пазарът е средата на офертите за „да“.",
           "Симулираме един дял по офертата за продажба при разлика поне 5 пр. п. след приблизителна такса. Без реални сделки. Извадката не доказва доходност.",""]
    if overdue:
        lines.extend([f"Изтекли без потвърден резултат · {overdue}. Извън оценката до потвърждение.",""])
    if note:
        lines.extend([note,""])
    if paired:
        model,market=zip(*paired)
        lines.append(f"Brier · модел {mean(model):.4f} · пазар {mean(market):.4f}. По-ниската оценка е по-добра.")
        if len(paired)<30:
            lines.append("Малка извадка. Разликата спрямо пазара е описателна и не доказва предимство.")
    if pnl:
        lines.append(f"Приключили позиции {len(pnl)} · виртуален резултат {sum(pnl):+.4f} USD · върху вложените средства {sum(pnl)/capital:+.2%}.")
    else:
        lines.append("Няма приключили виртуални позиции. Доходност не се изчислява.")
    return lines+["","| Дата | Над USDT | Модел | Пазар | Позиция | Резултат |","|---|---:|---:|---:|---|---|",*details]
