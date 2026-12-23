"""Read-only public Delta Exchange India market-data tracker."""
import argparse
import csv
import json
import math
import threading
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.parse import urlencode, urlparse

API = "https://api.india.delta.exchange/v2/"
SYMBOLS = ("XAUTUSD", "PAXGUSD")
STEP = 1800
START = int(datetime(2026, 4, 17, tzinfo=timezone.utc).timestamp())
HERE = Path(__file__).resolve().parent
CSV = HERE / "spread.csv"
LOCK = threading.RLock()
ROWS = {}
STATE = {"history_status": "Loading history", "quote_status": "Loading quotes", "quote": None,
         "last_history_check": None, "last_quote_check": None}

def get(endpoint, params=None):
    url = API + endpoint + ("?" + urlencode(params) if params else "")
    for attempt in range(3):
        try:
            with urlopen(Request(url, headers={"Accept": "application/json", "User-Agent": "GoldSpreadTracker/1.0"}), timeout=15) as r:
                data = json.load(r)
            if not data.get("success"):
                raise ValueError(str(data.get("error", "API returned failure")))
            return data["result"]
        except Exception:
            if attempt == 2:
                raise
            time.sleep(2 ** attempt)

def positive(value):
    x = float(value)
    if not math.isfinite(x) or x <= 0:
        raise ValueError("Invalid price")
    return x

def candles(symbol, start, end):
    result = {}
    for c in get("history/candles", {"resolution": "30m", "symbol": symbol, "start": start, "end": end}):
        t = int(c["time"])
        # API candle timestamps refer to the start; omit open/incomplete candles.
        if start <= t <= end and t % STEP == 0 and t + STEP <= time.time():
            result[t] = positive(c["close"])
    return result

def pair(a, b):
    return {t: (a[t], b[t]) for t in a.keys() & b.keys()}

def write_csv():
    temporary = CSV.with_suffix(".tmp")
    with temporary.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(("close_time_utc", "xaut_usd", "paxg_usd", "spread_usd", "spread_pct", "change_30m_usd"))
        previous = None
        for t, (x, p) in sorted(ROWS.items()):
            spread = x - p
            change = spread - previous[1] if previous and t - previous[0] == STEP else ""
            w.writerow((datetime.fromtimestamp(t + STEP, timezone.utc).isoformat(), x, p, round(spread, 10),
                        round(spread / p * 100, 10), round(change, 10) if change != "" else ""))
            previous = (t, spread)
    temporary.replace(CSV)

def load_csv():
    if not CSV.exists():
        return
    with CSV.open(newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            t = int(datetime.fromisoformat(r["close_time_utc"]).timestamp()) - STEP
            ROWS[t] = (positive(r["xaut_usd"]), positive(r["paxg_usd"]))

def fetch_window(start, end):
    a = candles(SYMBOLS[0], start, end)
    b = candles(SYMBOLS[1], start, end)
    with LOCK:
        ROWS.update(pair(a, b))
        write_csv()

def backfill(start, end):
    # 1,440 timestamps per request (~30 days), under documented 2,000 limit.
    for first in range(start, end + 1, 1440 * STEP):
        last = min(end, first + 1439 * STEP)
        fetch_window(first, last)
        with LOCK:
            STATE["history_status"] = f"Syncing: {len(ROWS):,} matched candles"
        time.sleep(0.15)

def history_worker():
    full_due = 0
    while True:
        try:
            end = int(time.time() // STEP) * STEP - STEP
            if time.time() >= full_due:
                if end >= START:
                    backfill(START, end)
                full_due = time.time() + 6 * 3600
            else:
                # Re-fetch recent two days; full sync catches missed older pages.
                backfill(max(START, end - 96 * STEP), end)
            with LOCK:
                times = sorted(ROWS)
                gaps = sum(max(0, (b-a)//STEP - 1) for a,b in zip(times,times[1:]))
                STATE.update(history_status=f"{len(times):,} paired readings • {gaps:,} missing intervals",
                             last_history_check=int(time.time()))
        except Exception as e:
            with LOCK:
                STATE["history_status"] = "History update failed; retrying: " + str(e)[:160]
        time.sleep(30)

def mid(ticker):
    q = ticker["quotes"]
    a, b = positive(q["best_ask"]), positive(q["best_bid"])
    if a < b:
        raise ValueError("Crossed order book; retry")
    return (a+b)/2

def quote_worker():
    while True:
        try:
            a = get("tickers/" + SYMBOLS[0])
            b = get("tickers/" + SYMBOLS[1])
            x, p = mid(a), mid(b)
            # Delta ticker timestamps are epoch microseconds.
            def stamp(t):
                n = float(t.get("timestamp", 0))
                return int(n / 1_000_000 if n > 1e14 else n / 1000 if n > 1e11 else n)
            source_time = min(stamp(a), stamp(b))
            status = "Live midpoint quotes" if source_time and time.time() - source_time < 35 else "Midpoint quotes • source timestamp stale or absent"
            with LOCK:
                STATE.update(quote={"x": x, "p": p, "time": source_time or int(time.time())},
                             quote_status=status, last_quote_check=int(time.time()))
        except Exception as e:
            with LOCK:
                STATE["quote_status"] = "Quotes unavailable/stale: " + str(e)[:140]
        time.sleep(10)

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/":
            data, content = (HERE/"tracker.html").read_bytes(), "text/html; charset=utf-8"
        elif path == "/api/history":
            with LOCK:
                data = json.dumps({"state": STATE, "rows": [[t+STEP, *v] for t,v in sorted(ROWS.items())]}).encode()
            content = "application/json"
        elif path == "/api/quote":
            with LOCK:
                data = json.dumps(STATE).encode()
            content = "application/json"
        elif path == "/spread.csv":
            with LOCK:
                data = CSV.read_bytes() if CSV.exists() else b"close_time_utc,xaut_usd,paxg_usd,spread_usd,spread_pct,change_30m_usd\n"
            content = "text/csv"
        else:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", content)
        self.send_header("Cache-Control", "no-store")
        if path == "/spread.csv":
            self.send_header("Content-Disposition", 'attachment; filename="spread.csv"')
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        try:
            self.wfile.write(data)
        except BrokenPipeError:
            pass

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    load_csv()
    threading.Thread(target=history_worker, daemon=True).start()
    threading.Thread(target=quote_worker, daemon=True).start()
    print(f"Tracker: http://127.0.0.1:{args.port} — Ctrl+C to stop", flush=True)
    with ThreadingHTTPServer(("127.0.0.1", args.port), Handler) as server:
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass

if __name__ == "__main__":
    main()
