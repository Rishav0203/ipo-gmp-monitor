import re
import math
import requests
import pandas as pd
import streamlit as st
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
    "Accept": "application/json, text/plain, */*",
    "Origin": "https://www.investorgain.com",
    "Referer": "https://www.investorgain.com/report/live-ipo-gmp/331/",
}


def clean_ipo_name(raw):
    s = BeautifulSoup(str(raw), "html.parser").get_text(" ", strip=True)
    s = re.sub(r"\[email\s*protected\]", "", s, flags=re.I)
    s = re.sub(r"\([^)]*%\)", "", s)
    s = re.sub(r"\b(?:Allotted|Listing\s*Today|Closes\s*Today)\b", "", s, flags=re.I)
    s = re.sub(r"\s*\(IPO\s*\)?[UOCCT]+\s*$", "", s, flags=re.I)
    s = re.sub(r"\s+(?:U|O|CT|C)\s*$", "", s)
    return re.sub(r"\s+", " ", s).strip()


def extract_clean_date_str(raw):
    if not raw:
        return "-"
    txt = BeautifulSoup(str(raw), "html.parser").get_text(" ", strip=True)
    m = re.search(r"\b(\d{1,2}-[A-Za-z]{3}(?:-\d{4})?)\b", txt)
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
    if val_str is None:
        return 0.0
    txt = BeautifulSoup(str(val_str), "html.parser").get_text(" ", strip=True)
    m = re.search(r"-?\d+(?:\.\d+)?", txt.replace(",", ""))
    return float(m.group(0)) if m else 0.0


def format_retail_odds(rii_val):
    if rii_val <= 0:
        return "Pending"
    if rii_val <= 1.0:
        return "1 out of 1"
    return f"1 out of {math.ceil(rii_val):,}"


def fetch_retail_sub_from_detail(sess, item_id, slug):
    """Fetches exact Retail (RII) subscription from InvestorGain's subscription endpoint."""
    if not item_id:
        return 0.0
    ts = int(datetime.now(IST).timestamp())
    # 1. Try InvestorGain's live subscription JSON endpoint
    for sub_url in (
        f"https://webnodejs.investorgain.com/cloud/ipo/ipo-subscription-read/{item_id}?v={ts}",
        f"https://www.investorgain.com/gmp/{slug}/{item_id}/" if slug else "",
    ):
        if not sub_url:
            continue
        try:
            r = sess.get(sub_url, headers=HEADERS, timeout=10)
            if r.status_code != 200:
                continue
            if "application/json" in r.headers.get("Content-Type", "") or r.text.strip().startswith("{"):
                js = r.json()
                data_obj = js.get("data") or js
                if isinstance(data_obj, dict):
                    for k in ("rii", "retail", "RII", "retail_sub", "rii_sub"):
                        if k in data_obj and parse_number(data_obj[k]) > 0:
                            return parse_number(data_obj[k])
                    # Check nested subscription rows list
                    sub_list = data_obj.get("ipo_subscription_detail") or data_obj.get("subscription") or []
                    if isinstance(sub_list, list):
                        for row in sub_list:
                            cat = str(row.get("category") or row.get("Category") or "").lower()
                            if "retail" in cat or "rii" in cat:
                                val = parse_number(row.get("subscription") or row.get("sub") or row.get("times"))
                                if val > 0:
                                    return val
            else:
                soup = BeautifulSoup(r.text, "html.parser")
                for tr in soup.select("table tr"):
                    cells = [td.get_text(" ", strip=True) for td in tr.find_all(["th", "td"])]
                    if cells and any("retail" in c.lower() or "rii" in c.lower() for c in cells):
                        for c in reversed(cells):
                            m = re.search(r"(\d+(?:\.\d+)?)\s*x?\b", c, flags=re.I)
                            if m and float(m.group(1)) > 0:
                                return float(m.group(1))
        except Exception:
            continue
    return 0.0


@st.cache_data(ttl=55)
def fetch_mainboard_ipos():
    now_ist = datetime.now(IST)
    today = now_ist.date()
    ts = int(now_ist.timestamp())
    fy_start = today.year if today.month >= 4 else today.year - 1
    fy_str = f"{fy_start}-{str(fy_start + 1)[-2:]}"

    sess = requests.Session()
    api_url = f"https://webnodejs.investorgain.com/cloud/report/data-read/331/1/{today.month}/{today.year}/{fy_str}/0/all?search=&v={ts}"

    r = sess.get(api_url, headers=HEADERS, timeout=20)
    r.raise_for_status()
    payload = r.json()
    records = payload.get("reportTableData") or []

    rows_out = []
    seen = set()

    for rec in records:
        cat = str(rec.get("~IPO_Category") or rec.get("Category") or "").lower()
        name_html = str(rec.get("Name") or rec.get("~ipo_name") or "")
        if "sme" in cat or "sme" in name_html.lower():
            continue

        display_name = clean_ipo_name(rec.get("~ipo_name") or name_html)
        if not display_name or display_name in seen:
            continue

        close_str = extract_clean_date_str(rec.get("Close") or rec.get("~Srt_Close") or "-")
        list_str = extract_clean_date_str(rec.get("Listing") or rec.get("~Str_Listing") or "-")
        close_dt = parse_ipo_date(close_str, today)
        list_dt = parse_ipo_date(list_str, today)

        # Keep IPOs visible until List Date passes
        if list_dt is not None:
            if list_dt < today:
                continue
        elif close_dt is not None:
            if close_dt < today:
                continue

        price_val = parse_number(rec.get("Price"))
        gmp_val = parse_number(rec.get("~GMP") if rec.get("~GMP") is not None else rec.get("GMP"))
        lot_val = int(parse_number(rec.get("Lot")))
        profit_lot = round(gmp_val * lot_val) if (gmp_val != 0 and lot_val > 0) else 0

        if price_val > 0:
            est_price = round(price_val + gmp_val)
            pct = (gmp_val / price_val) * 100
            est_display = f"Rs.{est_price:,} ({pct:+.2f}%)"
            gmp_display = f"₹{gmp_val:g} ({pct:.2f}%)" if gmp_val != 0 else "₹0 (0.00%)"
        else:
            est_display = "-"
            gmp_display = f"₹{gmp_val:g}" if gmp_val != 0 else "₹0 (0.00%)"

        # Extract true Retail (RII) subscription (not Total Sub)
        rii_val = 0.0
        for rii_key in ("~rii", "~RII", "RII", "Retail", "~retail_sub", "~RII_Sub"):
            if rii_key in rec and parse_number(rec[rii_key]) > 0:
                rii_val = parse_number(rec[rii_key])
                break

        # If RII is not directly in summary row, fetch from the IPO's subscription breakdown
        total_sub_val = parse_number(rec.get("Sub"))
        if rii_val <= 0 and total_sub_val > 0:
            item_id = rec.get("~id") or rec.get("id")
            slug = str(rec.get("~urlrewrite_folder_name") or "").strip("/")
            rii_val = fetch_retail_sub_from_detail(sess, item_id, slug)

        retail_odds = format_retail_odds(rii_val)
        star_prefix = "★ " if profit_lot > 2000 else ""
        seen.add(display_name)

        rows_out.append({
            "IPO Name": f"{star_prefix}{display_name}",
            "Price": f"Rs.{int(price_val):,}" if price_val > 0 else "-",
            "Est. List": est_display,
            "GMP": gmp_display,
            "Lot": f"{lot_val:,}" if lot_val > 0 else "-",
            "Profit/Lot": f"Rs.{profit_lot:,}" if profit_lot != 0 else "-",
            "Retail Odds": retail_odds,
            "Last Date": close_str,
            "List Date": list_str,
            "_profit": profit_lot,
            "_gmp": gmp_val,
            "_sort_dt": list_dt or close_dt or (today + timedelta(days=30)),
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
