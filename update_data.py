#!/usr/bin/env python3
"""Update data.json using only Python standard library.

Sources:
- FRED public CSV with cosd= (last 24 months only, fast <5KB payload, no API key)
  with curl fallback if urllib encounters timeout/TLS reset on GitHub runners.
- Yahoo Finance v8 chart JSON
If any individual indicator fails to fetch, the existing value in data.json is kept.
"""

from __future__ import annotations

import csv
import datetime as dt
import io
import json
import os
import shutil
import subprocess
import time
import urllib.parse
import urllib.request
from typing import Dict, List, Optional, Tuple

DATA_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data.json")
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/128.0.0.0 Safari/537.36"
)
TIMEOUT = 10
FRED_LOOKBACK_DAYS = 760  # ~25 months for reliable YoY calculation

# (item_id, fred_series_id, scale, decimals, mode)
# mode: "latest" = latest level, "yoy" = percent change vs 12 observations ago
FRED_SERIES: List[Tuple[str, str, float, int, str]] = [
    ("fed_rate", "DFF", 1.0, 2, "latest"),
    ("us2y", "DGS2", 1.0, 2, "latest"),
    ("us10y", "DGS10", 1.0, 2, "latest"),
    ("us30y", "DGS30", 1.0, 2, "latest"),
    ("spread_10_2", "T10Y2Y", 1.0, 2, "latest"),
    ("real_yield", "DFII10", 1.0, 2, "latest"),
    ("hy_oas", "BAMLH0A0HYM2", 1.0, 2, "latest"),
    ("walcl", "WALCL", 0.001, 1, "latest"),       # millions -> billions
    ("tga", "WTREGEN", 0.001, 1, "latest"),       # millions -> billions
    ("rrp", "RRPONTSYD", 1.0, 2, "latest"),       # already billions
    ("m2", "M2SL", 1.0, 1, "latest"),             # already billions
    ("core_pce", "PCEPILFE", 1.0, 1, "yoy"),      # index -> YoY %
    ("core_cpi", "CPILFESL", 1.0, 1, "yoy"),      # index -> YoY %
]

# (item_id, yahoo_symbol, decimals)
YAHOO_SERIES: List[Tuple[str, str, int]] = [
    ("us10y", "^TNX", 2),
    ("us30y", "^TYX", 2),
    ("vix", "^VIX", 2),
    ("dxy", "DX-Y.NYB", 2),
    ("usdkrw", "KRW=X", 2),
    ("wti", "CL=F", 2),
    ("copper", "HG=F", 3),
    ("gold", "GC=F", 1),
    ("sp500", "^GSPC", 2),
    ("nasdaq", "^IXIC", 2),
    ("kospi", "^KS11", 2),
]


def kst_now_str() -> str:
    kst = dt.timezone(dt.timedelta(hours=9))
    return dt.datetime.now(tz=kst).strftime("%Y-%m-%d %H:%M KST")


def fred_start_date() -> str:
    start = dt.date.today() - dt.timedelta(days=FRED_LOOKBACK_DAYS)
    return start.strftime("%Y-%m-%d")


def http_get_text(url: str, accept: str = "application/json, text/csv, */*;q=0.8", use_curl_fallback: bool = True) -> str:
    last_exc: Optional[Exception] = None

    # Primary: urllib.request
    try:
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": USER_AGENT,
                "Accept": accept,
                "Accept-Language": "en-US,en;q=0.9",
                "Connection": "close",
            },
        )
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            return resp.read().decode("utf-8", errors="replace")
    except Exception as exc:
        last_exc = exc

    # Fallback: curl (helps when Python urllib encounters TLS resets or slow handshakes on GitHub runners)
    if use_curl_fallback and shutil.which("curl"):
        try:
            proc = subprocess.run(
                [
                    "curl",
                    "-sSL",
                    "--max-time",
                    str(TIMEOUT),
                    "--connect-timeout",
                    "6",
                    "-A",
                    USER_AGENT,
                    "-H",
                    f"Accept: {accept}",
                    url,
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=TIMEOUT + 4,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                return proc.stdout
            raise RuntimeError(f"curl_rc_{proc.returncode}:{(proc.stderr or '').strip()[:40]}")
        except Exception as exc:
            last_exc = exc

    if last_exc is not None:
        raise last_exc
    raise RuntimeError("http_get_failed")


def parse_fred_csv(text: str) -> List[Tuple[str, float]]:
    rows: List[Tuple[str, float]] = []
    reader = csv.reader(io.StringIO(text))
    header = next(reader, None)
    if not header or len(header) < 2:
        raise ValueError("invalid_csv_header")
    for row in reader:
        if len(row) < 2:
            continue
        date_str, raw_val = row[0].strip(), row[1].strip()
        if not raw_val or raw_val == ".":
            continue
        try:
            rows.append((date_str, float(raw_val)))
        except ValueError:
            continue
    return rows


def fetch_fred(series_id: str, cosd: str) -> List[Tuple[str, float]]:
    params = urllib.parse.urlencode({"id": series_id, "cosd": cosd})
    url = f"https://fred.stlouisfed.org/graph/fredgraph.csv?{params}"
    last_exc: Optional[Exception] = None
    for attempt in range(2):  # 1 retry
        try:
            text = http_get_text(url, accept="text/csv, */*;q=0.8", use_curl_fallback=True)
            rows = parse_fred_csv(text)
            if len(rows) >= 2:
                return rows
            raise ValueError("insufficient_rows")
        except Exception as exc:
            last_exc = exc
            if attempt == 0:
                time.sleep(0.4)
    assert last_exc is not None
    raise last_exc


def fetch_yahoo(symbol: str) -> Optional[Tuple[float, float, str]]:
    encoded = urllib.parse.quote(symbol, safe="")
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{encoded}?interval=1d&range=5d"
    raw = http_get_text(url, accept="application/json, */*;q=0.8", use_curl_fallback=True)
    data = json.loads(raw)
    results = data.get("chart", {}).get("result") or []
    if not results:
        return None
    meta = results[0].get("meta", {})
    price = meta.get("regularMarketPrice")
    prev = meta.get("chartPreviousClose") or meta.get("previousClose")
    if price is None:
        return None
    if prev is None:
        prev = price
    market_time = meta.get("regularMarketTime")
    if isinstance(market_time, (int, float)):
        kst = dt.timezone(dt.timedelta(hours=9))
        as_of = dt.datetime.fromtimestamp(market_time, tz=kst).strftime("%Y-%m-%d %H:%M KST")
    else:
        as_of = kst_now_str()
    return float(price), float(prev), as_of


def load_data() -> dict:
    with open(DATA_FILE, "r", encoding="utf-8") as f:
        return json.load(f)


def save_data(data: dict) -> None:
    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")


def short_err(exc: Exception) -> str:
    msg = str(exc).strip().replace("\n", " ")
    if len(msg) > 40:
        msg = msg[:40]
    return f"{exc.__class__.__name__}:{msg}" if msg else exc.__class__.__name__


def main() -> int:
    data = load_data()
    items: List[dict] = data.get("items", [])
    item_map: Dict[str, dict] = {item["id"]: item for item in items if "id" in item}

    updated_fred = 0
    updated_yahoo = 0
    failed_fred: List[str] = []
    failed_yahoo: List[str] = []
    cosd = fred_start_date()

    # 1. FRED public CSV (filtered to last ~25 months)
    for idx, (item_id, series_id, scale, decimals, mode) in enumerate(FRED_SERIES):
        item = item_map.get(item_id)
        if not item:
            continue
        if idx > 0:
            time.sleep(0.15)
        try:
            rows = fetch_fred(series_id, cosd)
            if mode == "yoy":
                if len(rows) < 14:
                    raise ValueError(f"yoy_rows_{len(rows)}")
                cur_date, cur_idx = rows[-1]
                _, ago_idx = rows[-13]
                _, prev_idx = rows[-2]
                _, prev_ago_idx = rows[-14]
                if ago_idx == 0 or prev_ago_idx == 0:
                    raise ValueError("zero_denominator")
                item["value"] = round(((cur_idx / ago_idx) - 1.0) * 100.0, decimals)
                item["prev"] = round(((prev_idx / prev_ago_idx) - 1.0) * 100.0, decimals)
                item["asOf"] = f"{cur_date[:7]} FRED ({series_id})"
            else:
                cur_date, cur_raw = rows[-1]
                _, prev_raw = rows[-2]
                item["value"] = round(cur_raw * scale, decimals)
                item["prev"] = round(prev_raw * scale, decimals)
                item["asOf"] = f"{cur_date} FRED"
            updated_fred += 1
        except Exception as exc:
            failed_fred.append(f"{series_id}({short_err(exc)})")

    # 2. Yahoo Finance v8 chart JSON
    for item_id, symbol, decimals in YAHOO_SERIES:
        item = item_map.get(item_id)
        if not item:
            continue
        try:
            res = fetch_yahoo(symbol)
            if not res:
                raise ValueError("empty_response")
            price, prev, as_of = res
            item["value"] = round(price, decimals)
            item["prev"] = round(prev, decimals)
            item["asOf"] = f"{as_of} Yahoo"
            updated_yahoo += 1
        except Exception as exc:
            failed_yahoo.append(f"{symbol}({short_err(exc)})")

    # 3. Recompute derived metrics
    walcl = item_map.get("walcl")
    tga = item_map.get("tga")
    rrp = item_map.get("rrp")
    net_liq = item_map.get("net_liq")
    if walcl and tga and rrp and net_liq:
        net_liq["value"] = round((walcl["value"] - tga["value"] - rrp["value"]) / 1000.0, 2)
        net_liq["prev"] = round((walcl["prev"] - tga["prev"] - rrp["prev"]) / 1000.0, 2)
        net_liq["asOf"] = f"{kst_now_str()} 자동계산"

    us10y = item_map.get("us10y")
    us2y = item_map.get("us2y")
    spread = item_map.get("spread_10_2")
    if us10y and us2y and spread:
        spread["value"] = round(us10y["value"] - us2y["value"], 2)
        spread["prev"] = round(us10y["prev"] - us2y["prev"], 2)
        spread["asOf"] = f"{kst_now_str()} 자동계산"

    copper = item_map.get("copper")
    gold = item_map.get("gold")
    cu_au = item_map.get("cu_au")
    if copper and gold and cu_au and gold["value"] > 0 and gold["prev"] > 0:
        cu_au["value"] = round((copper["value"] / gold["value"]) * 1000.0, 3)
        cu_au["prev"] = round((copper["prev"] / gold["prev"]) * 1000.0, 3)
        cu_au["asOf"] = f"{kst_now_str()} 자동계산"

    total_updated = updated_fred + updated_yahoo
    now = kst_now_str()
    diag_parts: List[str] = []
    if failed_fred:
        diag_parts.append("FRED실패: " + ", ".join(failed_fred[:3]) + (f" 외 {len(failed_fred) - 3}건" if len(failed_fred) > 3 else ""))
    if failed_yahoo:
        diag_parts.append("Yahoo실패: " + ", ".join(failed_yahoo[:3]) + (f" 외 {len(failed_yahoo) - 3}건" if len(failed_yahoo) > 3 else ""))
    diag_suffix = (" | " + " / ".join(diag_parts)) if diag_parts else ""

    if total_updated > 0:
        data["lastUpdated"] = f"{now} (자동갱신 FRED {updated_fred}건 · Yahoo {updated_yahoo}건)"
        data["sourceNote"] = (
            f"최근 실행: {now} | cosd={cosd} | 성공 FRED {updated_fred}/{len(FRED_SERIES)}, "
            f"Yahoo {updated_yahoo}/{len(YAHOO_SERIES)}{diag_suffix}"
        )
    else:
        data["sourceNote"] = f"최근 실행({now}): 네트워크 제한으로 기존 검증 수치 유지{diag_suffix}"

    save_data(data)
    print(f"Done: FRED={updated_fred}/{len(FRED_SERIES)}, Yahoo={updated_yahoo}/{len(YAHOO_SERIES)} (cosd={cosd})")
    if failed_fred:
        print("FRED failed:", ", ".join(failed_fred[:6]))
    if failed_yahoo:
        print("Yahoo failed:", ", ".join(failed_yahoo[:6]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
