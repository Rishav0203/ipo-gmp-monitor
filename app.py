import re
import time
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


def fmt_rupee(val):
    return f"₹{val:,.2f}".rstrip("0").rstrip(".")


def extract_date(txt):
    m = re.search(r"\b\d{1,2}-[A-Za-z]{3}(?:-\d{2,4})?\b", str(txt))
    return m.group(0) if m else "-"


def clean_name(raw):
    txt = re.sub(r"\[email.*?\]", "", raw)
    txt = re.sub(r"\s*\([^)]*%[^)]*\)", "", txt)
    txt = re.sub(r"\s+(U|O|C|L|CT)$", "", txt.strip())
    return txt.strip()


def is_open_or_upcoming(raw_name, full_row_text):
    low = full_row_text.lower()
    if re.search(r"\bsme\b", low):
        return False
    if any(w in low for w in ["closed", "allotted", "listed", "withdrawn"]):
        return False
    # InvestorGain status suffix: U = Upcoming, O = Open, C = Closed, L = Listed
    if re.search(r"\b(C|L|CT)\s*$", raw_name.strip()):
        return False
    if "[email" in raw_name.lower():
        return False
    return True


def fetch_ig_html():
    scraper = cloudscraper.create_scraper(
        browser={"browser": "chrome", "platform": "windows", "mobile": False}
    )
    r = scraper.get("https://www.investorgain.com/report/live-ipo-gmp/331/", timeout=25)
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "html.parser")
    table = soup.select_one("table")
    if not table:
        raise RuntimeError("No table returned")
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
        raw_name = tds[i_name]
        if not is_open_or_upcoming(raw_name, " ".join(tds)):
            continue
        price = num(tds[i_price])
        gmp = num(tds[i_gmp])
        lot = int(num(tds[i_lot]))
        if price <= 0 or lot <= 0:
            continue
        rows.append((
            clean_name(raw_name),
            price,
            price + gmp,
            gmp,
            lot,
            gmp * lot,
            extract_date(tds[i_close]) if len(tds) > i_close else "-",
            extract_date(tds[i_list]) if len(tds) > i_list else "-",
        ))
    if not rows:
        raise RuntimeError("No open/upcoming Mainboard IPOs right now")
    return rows


@st.cache_data(ttl=180)
def get_cached_ipos():
    return fetch_ig_html()


if "last_good" not in st.session_state:
    st.session_state.last_good = None

now = datetime.now(ZoneInfo("Asia/Kolkata")).strftime("%d %b %Y, %H:%M:%S IST")
status_tag, last_err = "", ""

try:
    data = get_cached_ipos()
    if data:
        st.session_state.last_good = (data, now)
        status_tag = f"Updated: {now}"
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
            f'<td class="num">{fmt_rupee(price)}</td><td class="num">{fmt_rupee(est)}</td>'
            f'<td class="num">{fmt_rupee(gmp)}</td><td class="num">{lot:,}</td>'
            f'<td class="num">₹{prof:,.0f}</td><td class="ctr">{ld}</td>'
            f'<td class="ctr">{lsd}</td></tr>'
        )
    st.markdown(html + "</tbody></table>", unsafe_allow_html=True)
else:
    st.info(f"No open or upcoming Mainboard IPOs right now. ({last_err})")

st.caption("Auto-refreshes every 3 minutes with cloudscraper & cache protection")
time.sleep(180)
st.rerun()