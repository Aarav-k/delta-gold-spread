"""One-shot updater for GitHub Actions; reads public data only."""
import json, time
from pathlib import Path
import tracker

ROOT = Path(__file__).resolve().parent
DOCS = ROOT / "docs"
tracker.CSV = DOCS / "spread.csv"
tracker.load_csv()
end = int(time.time() // tracker.STEP) * tracker.STEP - tracker.STEP
start = tracker.START
if not tracker.ROWS:
    tracker.backfill(start, end)
else:
    times = sorted(tracker.ROWS)
    for a,b in zip(times,times[1:]):
        if b-a > tracker.STEP:
            tracker.backfill(a+tracker.STEP,b-tracker.STEP)
    tracker.backfill(max(start,min(times[-1]+tracker.STEP,end-96*tracker.STEP)),end)
times=sorted(tracker.ROWS)
if not times:
    raise RuntimeError("No paired market data")
gaps=sum((b-a)//tracker.STEP-1 for a,b in zip(times,times[1:]))
old={}
if (DOCS/"history.json").exists():
    old=json.loads((DOCS/"history.json").read_text(encoding="utf-8")).get("state",{})
state={"history_status":f"{len(times):,} paired readings • {gaps:,} missing intervals",
       "last_history_check":int(time.time()),"quote":old.get("quote"),"quote_status":"Scheduled snapshot unavailable"}
try:
    a,b=(tracker.get("tickers/"+s) for s in tracker.SYMBOLS)
    ts=min(int(float(r["timestamp"])/1_000_000) for r in (a,b))
    state["quote"]={"x":tracker.mid(a),"p":tracker.mid(b),"time":ts}
    state["quote_status"]="Scheduled midpoint snapshot"
except Exception as e:
    state["quote_status"]="Scheduled midpoint unavailable; last snapshot retained"
    print("Quote update failed:",type(e).__name__)
data={"state":state,"rows":[[t+tracker.STEP,*tracker.ROWS[t]] for t in times]}
tmp=DOCS/"history.tmp"
tmp.write_text(json.dumps(data,separators=(",",":")),encoding="utf-8")
tmp.replace(DOCS/"history.json")
print(state["history_status"])
