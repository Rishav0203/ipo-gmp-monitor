import re
import requests
import pandas as pd
import streamlit as st
import streamlit.components.v1 as components
from datetime import datetime
from bs4 import BeautifulSoup
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

st.set_page_config(page_title="IPO GMP & Retail Odds", page_icon="📈", layout="wide")

st.markdown("""
<style>
    .block-container { padding-top: 1rem; padding-bottom: 1rem; padding-left: 0.6rem; padding-right: 0.6rem; }
    h1 { font-size: 1.35rem !important; margin-bottom: 0.2rem !important; }
    .stDataFrame { font-size: 0.85rem; }
</style>
""", unsafe_allow_html=True)

HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36',
    'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
    'Accept-Language': 'en-US,en;q=0.9',
}

def parse_num(text):
    m = re.search(r'-?\d+(?:\.\d+)?', str(text).replace(',', ''))
    return float(m.group()) if m else None

def format_allotment_odds(sub_val):
    if sub_val is None or sub_val <= 0:
        return 'Pending'
    if sub_val <= 1.0:
        return '1 out of 1'
    return f'1 out of {max(2, round(sub_val))}'

def fetch_retail_map(sess):
    rii_by_id, rii_by_name = {}, {}
    try:
        sr = sess.get('https://www.investorgain.com/report/live-ipo-subscription-status/333/', headers=HEADERS, timeout=20)
        ssoup = BeautifulSoup(sr.text, 'html.parser')
        sheaders = [th.get_text(' ', strip=True).lower() for th in ssoup.select('table th')]
        i_rii = next((i for i, h in enumerate(sheaders) if 'rii' in h or 'retail' in h), 6)
        for tr in ssoup.select('table tr'):
            tds = [td.get_text(' ', strip=True) for td in tr.find_all('td')]
            if len(tds) > i_rii:
                val = parse_num(tds[i_rii])
                if val is not None:
                    a = tr.find('a', href=True)
                    if a:
                        m = re.search(r'/(\d+)/?$', a['href'])
                        if m:
                            rii_by_id[m.group(1)] = val
                    key = re.sub(r'\s+ipo.*$', '', tds[0], flags=re.I).strip().lower()
                    if key:
                        rii_by_name[key] = val
    except Exception:
        pass
    return rii_by_id, rii_by_name

def is_open_or_upcoming(close_str, list_str, row_text):
    low = row_text.lower()
    if any(t in low for t in ('sme', 'allotted', 'closed', 'listed')):
        return False
    today = datetime.now().date()
    year = today.year
    for d_str in (close_str, list_str):
        if d_str and d_str != '-':
            for fmt in ('%d-%b-%Y', '%d-%b'):
                try:
                    dt = datetime.strptime(f"{d_str.strip()}-{year}", '%d-%b-%Y').date() if fmt == '%d-%b' else datetime.strptime(d_str.strip(), fmt).date()
                    if fmt == '%d-%b' and (dt - today).days < -180:
                        dt = dt.replace(year=year + 1)
                    if d_str == close_str and dt < today:
                        return False
                    if d_str == list_str and dt <= today:
                        return False
                    break
                except ValueError:
                    pass
    return True

@st.cache_data(ttl=60, show_spinner="Fetching live IPO GMP & Retail Odds...")
def get_ipo_data():
    sess = requests.Session()
    sess.mount('https://', HTTPAdapter(max_retries=Retry(total=3, backoff_factor=1)))
    r = sess.get('https://www.investorgain.com/report/live-ipo-gmp/331/', headers=HEADERS, timeout=30)
    r.raise_for_status()
    soup = BeautifulSoup(r.text, 'html.parser')
    tables = soup.select('table')
    if not tables:
        return pd.DataFrame(), datetime.now().strftime('%H:%M:%S'), f"Blocked or empty HTML from InvestorGain (HTTP {r.status_code})"

    rii_by_id, rii_by_name = fetch_retail_map(sess)
    headers = [th.get_text(' ', strip=True).lower() for th in soup.select('table th')]
    idx = lambda ks, d: next((i for i, h in enumerate(headers) if any(k in h for k in ks)), d)
    i_name, i_gmp, i_price, i_sub, i_lot, i_close, i_list = (
        idx(['name'], 0), idx(['gmp'], 1), idx(['price'], 4),
        idx(['retail', 'sub'], 5), idx(['lot'], 7), idx(['close'], 9), idx(['listing'], 11)
    )

    rows = []
    for row in soup.select('table tr'):
        cols = [c.get_text(' ', strip=True) for c in row.find_all('td')]
        if len(cols) >= 7 and cols[i_name] and 'name' not in cols[i_name].lower():
            get = lambda i: cols[i] if i < len(cols) and cols[i] else '-'
            close_str = get(i_close).split()[0] if get(i_close) != '-' else '-'
            list_str = get(i_list).split()[0] if get(i_list) != '-' else '-'
            if not is_open_or_upcoming(close_str, list_str, ' '.join(cols)):
                continue

            price_str, lot_str = get(i_price), get(i_lot)
            name_clean = re.sub(r'\s*\(IPO\s*\)?[UOC]\s*$', '', get(i_name)).strip()

            a = row.find('a', href=True)
            m_id = re.search(r'/(\d+)/?$', a['href']) if a else None
            name_key = re.sub(r'\s+ipo.*$', '', name_clean, flags=re.I).strip().lower()
            retail_val = rii_by_id.get(m_id.group(1)) if m_id else None
            if retail_val is None:
                retail_val = rii_by_name.get(name_key)
            if retail_val is None and get(i_sub) != '-':
                retail_val = parse_num(get(i_sub))
            odds_str = format_allotment_odds(retail_val)

            gmp_raw = get(i_gmp)
            gmp_clean = (gmp_raw.split(')')[0] + ')' if ')' in gmp_raw else gmp_raw).replace('â‚¹ ', 'Rs.').replace('â‚¹', 'Rs.')
            p_val, l_val = parse_num(price_str), parse_num(lot_str)
            g_val = parse_num(gmp_clean) if '--' not in gmp_clean else 0.0

            est_str = f'Rs.{p_val + (g_val or 0.0):g} ({((g_val or 0.0) / p_val) * 100:+.1f}%)' if p_val else '-'
            profit = (g_val or 0.0) * l_val if (l_val is not None and '--' not in gmp_clean) else None
            profit_str = f'Rs.{profit:,.0f}' if profit is not None else '-'
            p_num = profit if profit is not None else -1e9
            is_star = p_num > 2000

            rows.append({
                'IPO Name': f'★ {name_clean}' if is_star else name_clean,
                'Price': f'Rs.{price_str}' if price_str != '-' else '-',
                'Est. List': est_str,
                'GMP': gmp_clean,
                'Lot': lot_str,
                'Profit/Lot': profit_str,
                'Retail Odds': odds_str,
                'Last Date': close_str,
                'List Date': list_str,
                '_profit_num': p_num
            })
    return pd.DataFrame(rows), datetime.now().strftime('%H:%M:%S'), None

st.title("📈 Mainboard IPOs & Retail Odds")
col1, col2 = st.columns([2, 1])
auto_refresh = col1.toggle("Auto-refresh (60s)", value=True)
if col2.button("🔄 Refresh Now"):
    st.cache_data.clear()
    st.rerun()

try:
    df, updated_at, err_msg = get_ipo_data()
except Exception as e:
    df, updated_at, err_msg = pd.DataFrame(), datetime.now().strftime('%H:%M:%S'), str(e)

st.caption(f"Last updated: {updated_at} • ★ Profit/Lot > ₹2,000")

def highlight_row(row):
    p = row['_profit_num']
    if p > 2000:
        return ['color: #ffffff; font-weight: bold; background-color: #1f2937'] * len(row)
    elif p >= 1000:
        return ['color: #22c55e; font-weight: 600'] * len(row)
    else:
        return ['color: #ef4444'] * len(row)

if err_msg:
    st.error(f"Fetch issue: {err_msg}")
elif not df.empty:
    styled = df.style.apply(highlight_row, axis=1)
    st.dataframe(
        styled,
        column_order=['IPO Name', 'Price', 'Est. List', 'GMP', 'Lot', 'Profit/Lot', 'Retail Odds', 'Last Date', 'List Date'],
        hide_index=True,
        use_container_width=True,
        height=460
    )
else:
    st.warning("No open or upcoming mainboard IPOs found.")

if auto_refresh:
    components.html("<script>setTimeout(function(){ window.parent.location.reload(); }, 60000);</script>", height=0)
