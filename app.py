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
    .block-container {
        padding-top: 1.0rem;
        padding-bottom: 1.5rem;
        padding-left: 0.8rem;
        padding-right: 0.8rem;
        max-width: 100%;
    }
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
    s = re.sub(r"\b(?:Allotted|Listing\s*Today|Closes\s*Today|Mainboard|SME|NSE|BSE|Open|Upcoming|Closed)\b", "", s, flags=re.I)
    s = re.sub(r"\s*\(IPO\s*\)?[UOCCT]+\s*$", "", s, flags=re.I)
    s = re.sub(r"\s+(?:U|O|CT|C)\s*$", "", s)
    return re.sub(r"\s+", " ", s).strip(" .·-")


def norm_key(name):
    s = clean_ipo_name(name).lower()
    s = re.sub(r"\b(?:ipo|limited|ltd|india|industries|technologies|holdings|trust|invit)\b", "", s)
    return re.sub(r"[^a-z0-9]+", "", s)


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


def format_retail_odds(rii_val):
    if rii_val <= 0:
        return "Pending"
    if rii_val <= 1.0:
        return "1 out of 1"
    return f"1 out of {math.ceil(rii_val):,}"


def fetch_ipowiz_gmp_map(sess, ts):
    """Fetches GMP rupee values for ALL IPOs (Open, Upcoming, Closed, Allotted) from IPOwiz's RSC payload + HTML table."""
    gmp_map = {}
    url = f"https://www.ipowiz.in/ipo-grey-market-premium-live-ipo-gmp?_={ts}"
    try:
        r = sess.get(url, headers=HEADERS, timeout=15)
        if r.status_code != 200:
            return gmp_map
        text = r.text.replace('\\"', '"')

        # 1. Extract ALL IPOs (including page 2 / Allotted / Upcoming) from Next.js RSC payload
        for name, gmp_str in re.findall(r'"children"\s*:\s*\[\s*"([^"]+)"\s*,\s*"\s*·\s*GMP\s*₹\s*(-?\d+(?:\.\d+)?)\s*"\s*\]', text):
            key = norm_key(name)
            if key and key not in gmp_map:
                gmp_map[key] = float(gmp_str)

        # 2. Fallback / supplement from visible HTML table
        soup = BeautifulSoup(r.text, "html.parser")
        for tr in soup.select("table tr"):
            cols = [td.get_text(" ", strip=True) for td in tr.find_all("td")]
            if len(cols) < 2:
                continue
            if "sme" in cols[0].lower() and "mainboard" not in cols[0].lower():
                continue
            key = norm_key(cols[0])
            if key and key not in gmp_map:
                gmp_map[key] = parse_number(cols[1])
    except Exception:
        pass
    return gmp_map


def lookup_gmp(display_name, gmp_map):
    k = norm_key(display_name)
    if k in gmp_map:
        return gmp_map[k]
    for mk, mv in gmp_map.items():
        if k and mk and (k in mk or mk in k):
            return mv
    return 0.0


def extract_raw_rii_from_cells(cells, i_rii=-1):
    if 0 <= i_rii < len(cells):
        cell = re.sub(r"1\s*out\s*of\s*\d+", "", cells[i_rii], flags=re.I)
        val = parse_number(cell)
        if val > 0:
            return val

    # InvestorGain report 333 column order: Total | QIB | NII | RII
    multiples = []
    for c in cells[1:]:
        if "out of" in c.lower() or "₹" in c or "rs" in c.lower() or "🔥" in c:
            continue
        m = re.search(r"\b(\d+(?:\.\d+)?)\s*x?\b", c, flags=re.I)
        if m:
            v = float(m.group(1))
            if 0 < v < 5000:
                multiples.append(v)
    if len(multiples) >= 4:
        return multiples[3]
    return 0.0


def fetch_rii_map(sess, ts):
    rii_map = {}
    try:
        sub_url = f"https://www.investorgain.com/report/ipo-subscription-live/333/?_={ts}"
        r = sess.get(sub_url, headers=HEADERS, timeout=15)
        if r.status_code != 200:
            return rii_map
        soup = BeautifulSoup(r.text, "html.parser")
        headers = [th.get_text(" ", strip=True).lower() for th in soup.select("table th")]

        i_name = next((i for i, h in enumerate(headers) if "name" in h or "ipo" in h), 0)
        i_rii = next(
            (i for i, h in enumerate(headers) if any(k in h for k in ("rii", "retail")) and "nii" not in h and "odds" not in h and "chance" not in h),
            -1,
        )

        for tr in soup.select("table tr"):
            cols = [td.get_text(" ", strip=True) for td in tr.find_all("td")]
            if len(cols) < 4 or not cols[i_name] or "name" in cols[i_name].lower():
                continue
            key = norm_key(cols[i_name])
            if not key:
                continue
            rii_val = extract_raw_rii_from_cells(cols, i_rii)
            if rii_val > 0:
                rii_map[key] = rii_val
    except Exception:
        pass
    return rii_map


def fetch_single_rii_fallback(sess, detail_url, ts):
    if not detail_url:
        return 0.0
    sub_page = detail_url.replace("/gmp/", "/subscription/")
    try:
        r = sess.get(f"{sub_page}?_={ts}", headers=HEADERS, timeout=10)
        if r.status_code == 200:
            soup = BeautifulSoup(r.text, "html.parser")
            for tr in soup.select("table tr"):
                cells = [td.get_text(" ", strip=True) for td in tr.find_all(["th", "td"])]
                if not cells:
                    continue
                cat = cells[0].lower()
                if any(k in cat for k in ("retail", "rii")) and "nii" not in cat:
                    for c in reversed(cells[1:]):
                        if "out of" in c.lower():
                            continue
                        m = re.search(r"(\d+(?:\.\d+)?)\s*x\b", c, flags=re.I)
                        if m and float(m.group(1)) > 0:
                            return float(m.group(1))
                    for c in reversed(cells[1:]):
                        if "out of" in c.lower() or "," in c:
                            continue
                        m = re.fullmatch(r"\d+(?:\.\d+)?", c.strip())
                        if m and float(m.group(0)) > 0:
                            return float(m.group(0))
    except Exception:
        pass
    return 0.0


@st.cache_data(ttl=55)
def fetch_mainboard_ipos():
    today = datetime.now(IST).date()
    ts = int(datetime.now(IST).timestamp())
    sess = requests.Session()

    gmp_map = fetch_ipowiz_gmp_map(sess, ts)
    rii_map = fetch_rii_map(sess, ts)

    ig_url = f"https://www.investorgain.com/report/live-ipo-gmp/331/?_={ts}"
    r = sess.get(ig_url, headers=HEADERS, timeout=20)
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "html.parser")

    headers = [th.get_text(" ", strip=True).lower() for th in soup.select("table th")]
    idx = lambda ks, d: next((i for i, h in enumerate(headers) if any(k in h for k in ks)), d)

    i_name = idx(["name"], 0)
    i_price = idx(["price"], 3)
    i_lot = idx(["lot"], 5)
    i_close = idx(["close"], 7)
    i_list = idx(["listing"], 9)

    rows_out = []
    seen = set()

    for tr in soup.select("table tbody tr"):
        cols = [td.get_text(" ", strip=True) for td in tr.find_all("td")]
        if len(cols) < 8 or not cols[i_name] or "name" in cols[i_name].lower():
            continue

        if "sme" in " ".join(cols).lower():
            continue

        display_name = clean_ipo_name(cols[i_name])
        if not display_name or display_name in seen:
            continue

        close_str = extract_clean_date_str(cols[i_close] if i_close < len(cols) else "-")
        list_str = extract_clean_date_str(cols[i_list] if i_list < len(cols) else "-")
        close_dt = parse_ipo_date(close_str, today)
        list_dt = parse_ipo_date(list_str, today)

        # Hide IPOs once List Date arrives (already listed)
        if list_dt is not None:
            if list_dt <= today:
                continue
        elif close_dt is not None:
            if close_dt < today:
                continue

        price_val = parse_number(cols[i_price] if i_price < len(cols) else "")
        lot_val = int(parse_number(cols[i_lot] if i_lot < len(cols) else ""))

        # GMP strictly from IPOwiz; everything else calculated automatically
        gmp_val = lookup_gmp(display_name, gmp_map)
        profit_lot = round(gmp_val * lot_val) if (gmp_val != 0 and lot_val > 0) else 0

        if price_val > 0:
            est_price = round(price_val + gmp_val)
            pct = (gmp_val / price_val) * 100
            est_display = f"Rs.{est_price:,} ({pct:+.2f}%)"
            gmp_display = f"₹{gmp_val:g} ({pct:.2f}%)"
        else:
            est_display = "-"
            gmp_display = f"₹{gmp_val:g}"

        has_sub = any(re.search(r"\d+(?:\.\d+)?\s*x\b", c, flags=re.I) for c in cols[1:5])
        k = norm_key(display_name)
        rii_val = rii_map.get(k, 0.0)
        if rii_val <= 0 and rii_map:
            for mk, mv in rii_map.items():
                if k in mk or mk in k:
                    rii_val = mv
                    break

        if rii_val <= 0 and has_sub:
            a_tag = tr.find("a", href=True)
            detail_url = ""
            if a_tag:
                href = a_tag["href"]
                detail_url = href if href.startswith("http") else f"https://www.investorgain.com{href}"
            rii_val = fetch_single_rii_fallback(sess, detail_url, ts)

        star_prefix = "★ " if profit_lot > 2000 else ""
        seen.add(display_name)

        rows_out.append({
            "IPO Name": f"{star_prefix}{display_name}",
            "Price": f"Rs.{int(price_val):,}" if price_val > 0 else "-",
            "Est. List": est_display,
            "GMP": gmp_display,
            "Lot": f"{lot_val:,}" if lot_val > 0 else "-",
            "Profit/Lot": f"Rs.{profit_lot:,}" if profit_lot != 0 else "-",
            "Retail Odds": format_retail_odds(rii_val),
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
    if profit > 2000:
        return ["background-color: #162436; color: #ffffff; font-weight: 600;"] * len(row)
    if gmp > 0:
        return ["color: #4ade80;"] * len(row)
    if gmp < 0:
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
    st.caption(f"Last updated: {now_ist} • ★ Profit/Lot > ₹2,000 • Showing upcoming, open & awaiting-listing IPOs")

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
        height=min(760, 44 + len(view_df) * 36),
    )


render_ipo_board()
