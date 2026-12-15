import re
import requests
import pandas as pd
import streamlit as st
from datetime import datetime, timezone, timedelta
from bs4 import BeautifulSoup

st.set_page_config(page_title="Mainboard IPOs & Retail Odds", page_icon="📈", layout="wide")

st.markdown("""
<style>
    .block-container { padding-top: 1.2rem; padding-bottom: 1.5rem; max-width: 1180px; }
    h1 { font-size: 1.35rem !important; margin-bottom: 0.25rem !important; }
</style>
""", unsafe_allow_html=True)

IST = timezone(timedelta(hours=5, minutes=30))

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept": "application/json, text/html, */*; q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}


def parse_ipo_date(d_str, today):
    if not d_str or str(d_str).strip() in ("", "-", "TBA", "NA"):
        return None
    clean_d = str(d_str).strip().split()[0]
    for fmt in ("%d-%b-%Y", "%d-%b", "%Y-%m-%d", "%d/%m/%Y"):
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


def parse_retail_odds(sub_text):
    if not sub_text:
        return "Pending"
    m = re.search(r"(\d+(?:\.\d+)?)\s*x", str(sub_text), flags=re.I)
    if not m:
        val = parse_number(sub_text)
    else:
        val = float(m.group(1))
    if val <= 0:
        return "Pending"
    if val <= 1.0:
        return "1 out of 1"
    return f"1 out of {round(val):,}"


@st.cache_data(ttl=55)
def fetch_mainboard_ipos():
    today = datetime.now(IST).date()
    ts = int(datetime.now(IST).timestamp())
    sess = requests.Session()
    url = f"https://www.investorgain.com/report/live-ipo-gmp/331/?_={ts}"
    r = sess.get(url, headers=HEADERS, timeout=20)
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "html.parser")

    headers = [th.get_text(" ", strip=True).lower() for th in soup.select("table th")]
    idx = lambda ks, d: next((i for i, h in enumerate(headers) if any(k in h for k in ks)), d)

    i_name = idx(["name"], 0)
    i_price = idx(["price"], 1)
    i_gmp = idx(["gmp"], 2)
    i_est = idx(["est", "listing price"], 3)
    i_sub = idx(["sub"], 5)
    i_lot = idx(["lot"], 7)
    i_open = idx(["open"], 8)
    i_close = idx(["close"], 9)
    i_boa = idx(["boa", "allotment"], 10)
    i_list = idx(["listing"], 11)

    rows_out = []
    seen = set()

    for tr in soup.select("table tr"):
        cols = [td.get_text(" ", strip=True) for td in tr.find_all("td")]
        if len(cols) < 8 or not cols[i_name] or "name" in cols[i_name].lower():
            continue

        row_blob = " ".join(cols).lower()
        if "sme" in row_blob:
            continue

        raw_name = re.sub(r"\([^)]*%\)", "", cols[i_name]).strip()
        raw_name = re.sub(r"\s+", " ", raw_name)
        if not raw_name or raw_name in seen:
            continue

        close_str = cols[i_close] if i_close < len(cols) else "-"
        list_str = cols[i_list] if i_list < len(cols) else "-"
        close_dt = parse_ipo_date(close_str, today)
        list_dt = parse_ipo_date(list_str, today)

        # Keep IPOs visible from Upcoming/Open all the way until List Date passes
        if list_dt is not None:
            if list_dt < today:
                continue
        elif close_dt is not None:
            if close_dt < today:
                continue

        price_val = parse_number(cols[i_price] if i_price < len(cols) else "")
        gmp_val = parse_number(cols[i_gmp] if i_gmp < len(cols) else "")
        lot_val = int(parse_number(cols[i_lot] if i_lot < len(cols) else ""))
        profit_lot = round(gmp_val * lot_val) if (gmp_val != 0 and lot_val > 0) else 0

        est_raw = cols[i_est] if i_est < len(cols) else "-"
        if est_raw in ("-", "") and price_val > 0:
            est_price = round(price_val + gmp_val)
            pct = (gmp_val / price_val) * 100
            est_display = f"Rs.{est_price:,} ({pct:+.2f}%)"
        else:
            est_display = est_raw

        gmp_raw = cols[i_gmp] if i_gmp < len(cols) else "-"
        sub_raw = cols[i_sub] if i_sub < len(cols) else ""
        retail_odds = parse_retail_odds(sub_raw)

        star_prefix = "★ " if profit_lot > 2000 else ""
        seen.add(raw_name)

        rows_out.append({
            "IPO Name": f"{star_prefix}{raw_name}",
            "Price": f"Rs.{int(price_val):,}" if price_val > 0 else "-",
            "Est. List": est_display,
            "GMP": gmp_raw,
            "Lot": f"{lot_val:,}" if lot_val > 0 else "-",
            "Profit/Lot": f"Rs.{profit_lot:,}" if profit_lot != 0 else "-",
            "Retail Odds": retail_odds,
            "Last Date": close_str,
            "List Date": list_str,
            "_profit": profit_lot,
            "_sort_dt": list_dt or close_dt or (today + timedelta(days=30)),
        })

    rows_out.sort(key=lambda x: x["_sort_dt"], reverse=True)
    return rows_out


def style_row(row):
    profit = row["_profit"]
    if profit > 2000:
        return ["background-color: #162436; color: #ffffff; font-weight: 600;"] * len(row)
    if profit > 0:
        return ["color: #4ade80;"] * len(row)
    if profit < 0:
        return ["color: #f87171;"] * len(row)
    return ["color: #d97706;"] * len(row)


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
    display_cols = ["IPO Name", "Price", "Est. List", "GMP", "Lot", "Profit/Lot", "Retail Odds", "Last Date", "List Date"]

    styled = (
        df[display_cols + ["_profit"]]
        .style
        .apply(style_row, axis=1)
        .hide(axis="columns", subset=["_profit"])
    )

    st.dataframe(
        styled,
        use_container_width=True,
        hide_index=True,
        height=min(750, 44 + len(df) * 36),
    )


render_ipo_board()
