import re
import math
import requests
import pandas as pd
import streamlit as st
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta
from bs4 import BeautifulSoup

st.set_page_config(page_title="Mainboard IPOs & Retail Odds", page_icon="📈", layout="wide")

st.markdown("""
<style>
    .block-container { padding-top: 1.1rem; padding-bottom: 1.5rem; max-width: 1220px; }
    h1 { font-size: 1.35rem !important; margin-bottom: 0.25rem !important; }
</style>
""", unsafe_allow_html=True)

IST = timezone(timedelta(hours=5, minutes=30))

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}


def clean_ipo_name(raw):
    s = str(raw)
    s = re.sub(r"\[email\s*protected\]", "", s, flags=re.I)
    s = re.sub(r"\([^)]*%\)", "", s)
    s = re.sub(r"\b(?:Allotted|Listing\s*Today|Closes\s*Today)\b", "", s, flags=re.I)
    s = re.sub(r"\s*\(IPO\s*\)?[UOCCT]+\s*$", "", s, flags=re.I)
    s = re.sub(r"\s+(?:U|O|CT|C)\s*$", "", s)
    return re.sub(r"\s+", " ", s).strip()


def extract_clean_date_str(raw):
    if not raw:
        return "-"
    m = re.search(r"\b(\d{1,2}-[A-Za-z]{3}(?:-\d{4})?)\b", str(raw))
    return m.group(1) if m else "-"


def parse_ipo_date(d_str, today):
    clean_d = extract_clean_date_str(d_str)
    if clean_d == "-":
        return None
    for fmt in ("%d-%b-%Y", "%d-%b"):
        try:
            if fmt == "%d-%b":
                dt = datetime.strptime(f"{clean_d}-{today.year}", "%d-%b-%Y").date()
                if (dt - today).days > 180:
                    dt = dt.replace(year=today.year - 1)
                elif (dt - today).days < -180:
                    dt = dt.replace(year=today.year + 1)
                return dt
            return datetime.strptime(clean_d, fmt).date()
        except ValueError:
            continue
    return None


def parse_number(val_str):
    if not val_str:
        return 0.0
    m = re.search(r"-?\d+(?:\.\d+)?", str(val_str).replace(",", ""))
    return float(m.group(0)) if m else 0.0


def format_gmp(raw_gmp):
    if not raw_gmp:
        return "₹0 (0.00%)"
    s = str(raw_gmp).strip()
    m = re.search(r"(₹\s*-?\d+(?:\.\d+)?|--)\s*\((-?\d+(?:\.\d+)?%)\)", s)
    if m:
        amt = "₹0" if m.group(1) == "--" else m.group(1).replace(" ", "")
        return f"{amt} ({m.group(2)})"
    val = parse_number(s)
    return "₹0 (0.00%)" if val == 0 else f"₹{val:g}"


def format_retail_odds(rii_val):
    if rii_val <= 0:
        return "Pending"
    if rii_val <= 1.0:
        return "1 out of 1"
    return f"1 out of {math.ceil(rii_val):,}"


def fetch_retail_rii(detail_url):
    """Fetches true Retail (RII) subscription from the IPO's InvestorGain detail page or subscription API."""
    if not detail_url:
        return 0.0
    ts = int(datetime.now(IST).timestamp())
    id_match = re.search(r"/(\d+)/?$", detail_url)
    ipo_id = id_match.group(1) if id_match else None

    # 1. Try direct JSON subscription endpoint if ID is available
    if ipo_id:
        try:
            api_u = f"https://webnodejs.investorgain.com/cloud/ipo/ipo-subscription-read/{ipo_id}?v={ts}"
            r_api = requests.get(api_u, headers={**HEADERS, "Accept": "application/json"}, timeout=8)
            if r_api.status_code == 200 and r_api.text.strip().startswith("{"):
                js = r_api.json()
                d_obj = js.get("data") or js
                if isinstance(d_obj, dict):
                    for k in ("rii", "retail", "RII", "retail_sub", "rii_sub"):
                        val = parse_number(str(d_obj.get(k, "")))
                        if val > 0:
                            return val
                    sub_rows = d_obj.get("ipo_subscription_detail") or d_obj.get("subscription") or []
                    if isinstance(sub_rows, list):
                        for sr in sub_rows:
                            cat = str(sr.get("category") or sr.get("Category") or "").lower()
                            if "retail" in cat or "rii" in cat:
                                val = parse_number(str(sr.get("subscription") or sr.get("sub") or sr.get("times") or ""))
                                if val > 0:
                                    return val
        except Exception:
            pass

    # 2. Parse Retail (RII) row directly from the IPO detail page HTML table
    try:
        r = requests.get(f"{detail_url}?_={ts}", headers=HEADERS, timeout=10)
        if r.status_code == 200:
            soup = BeautifulSoup(r.text, "html.parser")
            for tr in soup.select("table tr"):
                cells = [td.get_text(" ", strip=True) for td in tr.find_all(["th", "td"])]
                if not cells:
                    continue
                first_col = cells[0].lower()
                if any(k in first_col for k in ("retail", "rii")):
                    # Look for the subscription 'times' column (usually last or second-to-last column)
                    for c in reversed(cells[1:]):
                        m = re.search(r"(\d+(?:\.\d+)?)\s*x?\b", c, flags=re.I)
                        if m and float(m.group(1)) > 0:
                            return float(m.group(1))
    except Exception:
        pass
    return 0.0


@st.cache_data(ttl=55)
def fetch_mainboard_ipos():
    today = datetime.now(IST).date()
    ts = int(datetime.now(IST).timestamp())
    url = f"https://www.investorgain.com/report/live-ipo-gmp/331/?_={ts}"
    r = requests.get(url, headers=HEADERS, timeout=20)
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "html.parser")

    headers = [th.get_text(" ", strip=True).lower() for th in soup.select("table th")]
    idx = lambda ks, d: next((i for i, h in enumerate(headers) if any(k in h for k in ks)), d)

    i_name = idx(["name"], 0)
    i_price = idx(["price"], 1)
    i_gmp = idx(["gmp"], 2)
    i_lot = idx(["lot"], 6)
    i_close = idx(["close"], 8)
    i_list = idx(["listing"], 10)

    candidates = []
    seen = set()

    for tr in soup.select("table tr"):
        cols = [td.get_text(" ", strip=True) for td in tr.find_all("td")]
        if len(cols) < 8 or not cols[i_name] or "name" in cols[i_name].lower():
            continue

        row_blob = " ".join(cols).lower()
        if "sme" in row_blob:
            continue

        display_name = clean_ipo_name(cols[i_name])
        if not display_name or display_name in seen:
            continue

        close_str = extract_clean_date_str(cols[i_close] if i_close < len(cols) else "-")
        list_str = extract_clean_date_str(cols[i_list] if i_list < len(cols) else "-")
        close_dt = parse_ipo_date(close_str, today)
        list_dt = parse_ipo_date(list_str, today)

        # Keep IPOs visible until List Date passes
        if list_dt is not None:
            if list_dt < today:
                continue
        elif close_dt is not None:
            if close_dt < today:
                continue

        price_val = parse_number(cols[i_price] if i_price < len(cols) else "")
        gmp_raw = cols[i_gmp] if i_gmp < len(cols) else ""
        gmp_val = parse_number(gmp_raw) if "--" not in gmp_raw.split("(")[0] else 0.0

        has_sub = False
        lot_val = 0
        for c in cols[3:9]:
            if re.search(r"\d+(?:\.\d+)?\s*x\b", c, flags=re.I):
                has_sub = True
            elif re.fullmatch(r"[\d,]+", c.strip()) and 1 <= int(c.replace(",", "")) <= 50000:
                lot_val = int(c.replace(",", ""))

        if lot_val == 0 and i_lot < len(cols):
            lot_val = int(parse_number(cols[i_lot]))

        a_tag = tr.find("a", href=True)
        detail_url = ""
        if a_tag:
            href = a_tag["href"]
            detail_url = href if href.startswith("http") else f"https://www.investorgain.com{href}"

        seen.add(display_name)
        candidates.append({
            "display_name": display_name,
            "price_val": price_val,
            "gmp_raw": gmp_raw,
            "gmp_val": gmp_val,
            "lot_val": lot_val,
            "has_sub": has_sub,
            "detail_url": detail_url,
            "close_str": close_str,
            "list_str": list_str,
            "sort_dt": list_dt or close_dt or (today + timedelta(days=30)),
        })

    # Fetch true Retail (RII) subscription in parallel only for IPOs that have active/closed bids
    active_urls = [c["detail_url"] if c["has_sub"] else "" for c in candidates]
    if any(active_urls):
        with ThreadPoolExecutor(max_workers=6) as ex:
            rii_results = list(ex.map(fetch_retail_rii, active_urls))
    else:
        rii_results = [0.0] * len(candidates)

    rows_out = []
    for c, rii_val in zip(candidates, rii_results):
        price_val = c["price_val"]
        gmp_val = c["gmp_val"]
        lot_val = c["lot_val"]
        profit_lot = round(gmp_val * lot_val) if (gmp_val != 0 and lot_val > 0) else 0

        if price_val > 0:
            est_price = round(price_val + gmp_val)
            pct = (gmp_val / price_val) * 100
            est_display = f"Rs.{est_price:,} ({pct:+.2f}%)"
        else:
            est_display = "-"

        star_prefix = "★ " if profit_lot > 2000 else ""
        rows_out.append({
            "IPO Name": f"{star_prefix}{c['display_name']}",
            "Price": f"Rs.{int(price_val):,}" if price_val > 0 else "-",
            "Est. List": est_display,
            "GMP": format_gmp(c["gmp_raw"]),
            "Lot": f"{lot_val:,}" if lot_val > 0 else "-",
            "Profit/Lot": f"Rs.{profit_lot:,}" if profit_lot != 0 else "-",
            "Retail Odds": format_retail_odds(rii_val),
            "Last Date": c["close_str"],
            "List Date": c["list_str"],
            "_profit": profit_lot,
            "_gmp": gmp_val,
            "_sort_dt": c["sort_dt"],
        })

    rows_out.sort(key=lambda x: x["_sort_dt"], reverse=True)
    return rows_out


def style_row(row, profits, gmps):
    idx = row.name
    profit = profits[idx]
    gmp = gmps[idx]
    base_pad = "padding: 6px 12px;"
    if profit > 2000:
        return [f"{base_pad} background-color: #162436; color: #ffffff; font-weight: 600;"] * len(row)
    if gmp > 0:
        return [f"{base_pad} color: #4ade80;"] * len(row)
    if gmp < 0:
        return [f"{base_pad} color: #f87171;"] * len(row)
    return [f"{base_pad} color: #d97706;"] * len(row)


st.title("📈 Mainboard IPOs & Retail Odds")

ctrl_col1, ctrl_col2 = st.columns([4, 1])
with ctrl_col1:
    auto_refresh = st.toggle("Auto-refresh (60s)", value=True)
with ctrl_col2:
    if st.button("🔄 Refresh Now", use_container_width=True):
        st.cache_data.clear()
        st.rerun()


@st.fragment(run_every="60s" if auto_refresh else None)
def render_ipo_board():
    now_ist = datetime.now(IST).strftime("%H:%M:%S IST")
    st.caption(f"Last updated: {now_ist} • ★ Profit/Lot > ₹2,000 • Showing all active & closed IPOs until listing")

    try:
        data = fetch_mainboard_ipos()
    except Exception as e:
        st.error(f"Error fetching live IPO data: {e}")
        return

    if not data:
        st.info("No active or awaiting-listing Mainboard IPOs found.")
        return

    df = pd.DataFrame(data)
    profits = df["_profit"].tolist()
    gmps = df["_gmp"].tolist()

    display_cols = ["IPO Name", "Price", "Est. List", "GMP", "Lot", "Profit/Lot", "Retail Odds", "Last Date", "List Date"]
    view_df = df[display_cols].copy()

    styled = view_df.style.apply(style_row, profits=profits, gmps=gmps, axis=1)

    st.dataframe(
        styled,
        use_container_width=True,
        hide_index=True,
        height=min(760, 44 + len(view_df) * 37),
        column_config={
            "IPO Name": st.column_config.TextColumn("IPO Name", width="medium"),
            "Price": st.column_config.TextColumn("Price", width="small"),
            "Est. List": st.column_config.TextColumn("Est. List", width="medium"),
            "GMP": st.column_config.TextColumn("GMP", width="medium"),
            "Lot": st.column_config.TextColumn("Lot", width="small"),
            "Profit/Lot": st.column_config.TextColumn("Profit/Lot", width="small"),
            "Retail Odds": st.column_config.TextColumn("Retail Odds", width="small"),
            "Last Date": st.column_config.TextColumn("Last Date", width="small"),
            "List Date": st.column_config.TextColumn("List Date", width="small"),
        },
    )


render_ipo_board()
