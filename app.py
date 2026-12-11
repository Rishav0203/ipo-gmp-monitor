import re, time, requests, streamlit as st
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
from bs4 import BeautifulSoup
from datetime import datetime
from zoneinfo import ZoneInfo

st.set_page_config(page_title='Mainboard IPO GMP Monitor', layout='wide')
st.markdown('''<style>
body, .stApp { background-color: #0e1117; color: #fafafa; }
table { width: 100%; border-collapse: collapse; font-family: monospace; font-size: 14px; }
th, td { border: 1px solid #333; padding: 8px 10px; white-space: nowrap; }
th { background-color: #161b22; color: #e6edf3; text-align: left; }
.num { text-align: right; } .ctr { text-align: center; }
.star { color: #ffffff; font-weight: bold; }
.green { color: #3fb950; } .red { color: #f85149; }
</style>''', unsafe_allow_html=True)

TARGET = 'https://www.investorgain.com/report/live-ipo-gmp/331/'

def num(txt):
    m = re.findall(r'-?\d+(?:\s\d+)?', str(txt).replace(',', ''))
    return float(m[0]) if m else 0.0

def make_session():
    s = requests.Session()
    retries = Retry(total=3, backoff_factor=1.5, status_forcelist=[429, 500, 502, 503, 504])
    s.mount('https://', HTTPAdapter(max_retries=retries))
    s.headers.update({
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36',
        'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
        'Accept-Language': 'en-IN,en-GB;q=0.9,en-US;q=0.8,en;q=0.7',
        'Referer': 'https://www.investorgain.com/',
        'Connection': 'keep-alive'
    })
    return s

def fetch_html():
    s = make_session()
    sources = [
        ('Direct', TARGET),
        ('Relay-1', f'https://api.allorigins.win/raw?url={TARGET}'),
        ('Relay-2', f'https://api.codetabs.com/v1/proxy?quest={TARGET}')
    ]
    last_err = None
    for label, url in sources:
        try:
            r = s.get(url, timeout=30)
            if r.status_code == 200 and '<table' in r.text.lower():
                return r.text, label
        except Exception as e:
            last_err = e
    raise RuntimeError(f'All routes blocked/failed ({last_err})')

@st.cache_data(ttl=180)
def fetch_ipos():
    html_text, route = fetch_html()
    soup = BeautifulSoup(html_text, 'html.parser')
    rows = []
    for tr in soup.select('table tr')[1:]:
        tds = [td.get_text(' ', strip=True) for td in tr.find_all(['td', 'th'])]
        if len(tds) < 7:
            continue
        name = tds[0]
        low = ' '.join(tds).lower()
        if 'sme' in low or any(w in low for w in ['closed', 'allotted', 'listed']):
            continue
        price = num(tds[2])
        gmp = num(tds[3])
        lot = int(num(tds[5]))
        if price <= 0 or lot <= 0:
            continue
        est = price + gmp
        prof = gmp * lot
        rows.append((name, price, est, gmp, lot, prof, tds[6], tds[7] if len(tds) > 7 else '-'))
    return rows, route

if 'last_good' not in st.session_state:
    st.session_state.last_good = None

now = datetime.now(ZoneInfo('Asia/Kolkata')).strftime('%d %b %Y, %H:%M:%S IST')
status_tag = ''
try:
    data, route = fetch_ipos()
    if data:
        st.session_state.last_good = (data, now)
        status_tag = f'Updated: {now} | {route}'
except Exception:
    pass

if st.session_state.last_good:
    data, fetched_at = st.session_state.last_good
    if not status_tag:
        status_tag = f'Cached from: {fetched_at}'
    st.markdown(f'### Mainboard IPO GMP Monitor ({status_tag})')
    html = '<table><thead><tr><th>IPO Name</th><th class="num">Price</th><th class="num">Est. List</th><th class="num">GMP</th><th class="num">Lot</th><th class="num">Profit/Lot</th><th class="ctr">Last Date</th><th class="ctr">List Date</th></tr></thead><tbody>'
    for name, price, est, gmp, lot, prof, ld, lsd in data:
        cls = 'star' if prof > 2000 else ('green' if prof >= 1000 else 'red')
        disp = f'★ {name}' if prof > 2000 else name
        html += f'<tr class="{cls}"><td>{disp}</td><td class="num">₹{price:,.0f}</td><td class="num">₹{est:,.0f}</td><td class="num">₹{gmp:,.0f}</td><td class="num">{lot:,}</td><td class="num">₹{prof:,.0f}</td><td class="ctr">{ld}</td><td class="ctr">{lsd}</td></tr>'
    html += '</tbody></table>'
    st.markdown(html, unsafe_allow_html=True)
else:
    st.warning('Fetching Mainboard IPO data... will retry automatically.')

st.caption('Auto-refreshes every 3 minutes with multi-route fallback & cache protection')
time.sleep(180)
st.rerun()
