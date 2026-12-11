import re
import time
import json
import cloudscraper
import streamlit as st
from bs4 import BeautifulSoup
from datetime import datetime
from zoneinfo import ZoneInfo

st.set_page_config(page_title="Mainboard IPO GMP Monitor", layout="wide")

st.markdown("""<style>
body, .stApp { background-color: #0e1117; color: #fafafa; }
table { width: 100%; border-collapse: collapse; font-family: monospace; font-size: 14px; }
th, td { border: 1px solid #333; padding: 8px 10px; white-space: nowrap; }
th { background-color: #161b22; color: #e6edf3; text-align: left; }
.num { text-align: right; }
.ctr { text-align: center; }
.star { color: #ffffff; font-weight: bold; }
.green { color: #3fb950; }
.red { color: #f85149; }
</style>""", unsafe_allow_html=True)


def num(txt):
    m = re.findall(r"-?\d+(?:\.\d+)?", str(txt).replace(",", ""))
    return float(m[0]) if m else 0.0


def clean(txt):
    return BeautifulSoup(str(txt), "html.parser").get_text(" ", strip=True)


def is_open_mainboard(text_blob):
    low = text_blob.lower()
    if re.search(r"\bsme\b", low):
        return False
    if any(w in low for w in ["closed", "allotted", "listed", "withdrawn"]):
        return False
    return True


def fetch_ig_json(scraper):
    now = datetime.now(ZoneInfo("Asia/Kolkata"))
    url = f"https://webnodejs.investorgain.com/cloud/report/data-read/331/1/{now.month}/{now.year}/{now.year}-27/0/all?v={int(time.time())}"
    r = scraper.get(
        url,
        headers={
            "Referer": "https://www.investorgain.com/",
            "Origin": "https://www.investorgain.com",
        },
        timeout=25,
    )
    r.raise_for_status()
    items = r.json().get("reportTableData", [])
    rows = []
    for item in items:
        cleaned = {k.lstrip("~"): clean(v) for k, v in item.items()}
        name = cleaned.get("IPO") or cleaned.get("Name") or ""
        status_str = f"{name} {cleaned.get('Status', '')} {cleaned.get('Category', '')}"
        if not name or not is_open_mainboard(status_str):
            continue
        price = num(cleaned.get("Price", 0))
        gmp = num(cleaned.get("GMP", 0))
        lot = int(num(cleaned.get("Lot") or cleaned.get("Min Lot") or 0))
        if price <= 0 or lot <= 0:
            continue
        rows.append((
            name,
            price,
            price + gmp,
            gmp,
            lot,
            gmp * lot,
            cleaned.get("Close", "-"),
            cleaned.get("Listing", "-"),
        ))
    return rows, f"IG-API ({len(items)} raw)"


def fetch_ig_html(scraper):
    r = scraper.get("https://www.investorgain.com/report/live-ipo-gmp/331/", timeout=25)
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "html.parser")
    table = soup.select_one("table")
    if not table:
        return [], "IG-HTML (no table)"
    trs = table.select("tr")
    headers = [th.get_text(" ", strip=True).lower() for th in trs[0].find_all(["th", "td"])]

    def col_idx(keywords, default):
        for i, h in enumerate(headers):
            if any(k in h for k in keywords):
                return i
        return default

    i_name = col_idx(["ipo", "name"], 0)
    i_price = col_idx(["price"], 1)
    i_gmp = col_idx(["gmp"], 2)
    i_lot = col_idx(["lot"], 4)
    i_close = col_idx(["close"], 6)
    i_list = col_idx(["listing", "list"], 7)

    rows = []
    for tr in trs[1:]:
        tds = [td.get_text(" ", strip=True) for td in tr.find_all(["td", "th"])]
        if len(tds) <= max(i_name, i_price, i_gmp, i_lot):
            continue
        if not is_open_mainboard(" ".join(tds)):
            continue
        price = num(tds[i_price])
        gmp = num(tds[i_gmp])
        lot = int(num(tds[i_lot]))
        if price <= 0 or lot <= 0:
            continue
        rows.append((
            tds[i_name],
            price,
            price + gmp,
            gmp,
            lot,
            gmp * lot,
            tds[i_close] if len(tds) > i_close else "-",
            tds[i_list] if len(tds) > i_list else "-",
        ))
    return rows, f"IG-HTML ({len(trs)-1} raw)"


@st.cache_data(ttl=180)
def fetch_ipos():
    scraper = cloudscraper.create_scraper(
        browser={"browser": "chrome", "platform": "windows", "mobile": False}
    )
    notes = []
    for fn in (fetch_ig_json, fetch_ig_html):
        try:
            rows, route = fn(scraper)
            if rows:
                return rows, route
            notes.append(f"{route}: 0 open mainboard")
        except Exception as e:
            notes.append(str(e))
    raise RuntimeError(" | ".join(notes))


if "last_good" not in st.session_state:
    st.session_state.last_good = None

now = datetime.now(ZoneInfo("Asia/Kolkata")).strftime("%d %b %Y, %H:%M:%S IST")
status_tag, last_err = "", ""

try:
    data, route = fetch_ipos()
    if data:
        st.session_state.last_good = (data, now)
        status_tag = f"Updated: {now} | {route}"
except Exception as e:
    last_err = str(e)

if st.session_state.last_good:
    data, fetched_at = st.session_state.last_good
    if not status_tag:
        status_tag = f"Cached from: {fetched_at}"
    st.markdown(f"### Mainboard IPO GMP Monitor ({status_tag})")
    html = (
        '<table><thead><tr>'
        '<th>IPO Name</th><th class="num">Price</th><th class="num">Est. List</th>'
        '<th class="num">GMP</th><th class="num">Lot</th><th class="num">Profit/Lot</th>'
        '<th class="ctr">Last Date</th><th class="ctr">List Date</th>'
        '</tr></thead><tbody>'
    )
    for name, price, est, gmp, lot, prof, ld, lsd in data:
        cls = "star" if prof > 2000 else ("green" if prof >= 1000 else "red")
        disp = f"★ {name}" if prof > 2000 else name
        html += (
            f'<tr class="{cls}"><td>{disp}</td>'
            f'<td class="num">₹{price:,.0f}</td><td class="num">₹{est:,.0f}</td>'
            f'<td class="num">₹{gmp:,.0f}</td><td class="num">{lot:,}</td>'
            f'<td class="num">₹{prof:,.0f}</td><td class="ctr">{ld}</td>'
            f'<td class="ctr">{lsd}</td></tr>'
        )
    st.markdown(html + "</tbody></table>", unsafe_allow_html=True)
else:
    st.warning(f"No open/upcoming Mainboard IPOs right now or parser mismatch. ({last_err})")

st.caption("Auto-refreshes every 3 minutes with cloudscraper & cache protection")
time.sleep(180)
st.rerun()