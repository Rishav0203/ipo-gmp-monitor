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
    rows = []
    for item in r.json().get("reportTableData", []):
        low = json.dumps(item).lower()
        if "sme" in low or any(w in low for w in ["closed", "allotted", "listed"]):
            continue
        price = num(clean(item.get("Price", 0)))
        gmp = num(clean(item.get("GMP", 0)))
        lot = int(num(clean(item.get("Lot", 0))))
        if price <= 0 or lot <= 0:
            continue
        rows.append((
            clean(item.get("IPO", "")),
            price,
            price + gmp,
            gmp,
            lot,
            gmp * lot,
            clean(item.get("Close", "-")),
            clean(item.get("Listing", "-")),
        ))
    return rows, "IG-API"


def fetch_ig_html(scraper):
    r = scraper.get("https://www.investorgain.com/report/live-ipo-gmp/331/", timeout=25)
    r.raise_for_status()
    rows = []
    for tr in BeautifulSoup(r.text, "html.parser").select("table tr")[1:]:
        tds = [td.get_text(" ", strip=True) for td in tr.find_all(["td", "th"])]
        if len(tds) < 7:
            continue
        low = " ".join(tds).lower()
        if "sme" in low or any(w in low for w in ["closed", "allotted", "listed"]):
            continue
        price = num(tds[2])
        gmp = num(tds[3])
        lot = int(num(tds[5]))
        if price <= 0 or lot <= 0:
            continue
        rows.append((
            tds[0],
            price,
            price + gmp,
            gmp,
            lot,
            gmp * lot,
            tds[6],
            tds[7] if len(tds) > 7 else "-",
        ))
    return rows, "IG-HTML"


@st.cache_data(ttl=180)
def fetch_ipos():
    scraper = cloudscraper.create_scraper(
        browser={"browser": "chrome", "platform": "windows", "mobile": False}
    )
    errs = []
    for fn in (fetch_ig_json, fetch_ig_html):
        try:
            rows, route = fn(scraper)
            if rows:
                return rows, route
        except Exception as e:
            errs.append(str(e))
    raise RuntimeError(" | ".join(errs) if errs else "No open Mainboard IPOs found")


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
    st.warning(f"Fetching Mainboard IPO data... will retry automatically. (Detail: {last_err})")

st.caption("Auto-refreshes every 3 minutes with cloudscraper & cache protection")
time.sleep(180)
st.rerun()
