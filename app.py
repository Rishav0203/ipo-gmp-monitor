import re
import requests
import pandas as pd
import streamlit as st
from datetime import datetime, timezone, timedelta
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

IST = timezone(timedelta(hours=5, minutes=30))

HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36',
    'Accept': 'application/json, text/html, */*;q=0.8',
    'Accept-Language': 'en-US,en;q=0.9',
    'Referer': 'https://www.investorgain.com/report/live-ipo-subscription-status/333/',
}


def now_ist():
    return datetime.now(IST)


def parse_num(text):
    m = re.search(r'-?\d+(?:\.\d+)?', str(text).replace(',', ''))
    return float(m.group()) if m else None


def format_allotment_odds(sub_val):
    if sub_val is None or sub_val <= 0:
        return 'Pending'
    if sub_val <= 1.0:
        return '1 out of 1'
    return f'1 out of {max(2, round(sub_val))}'


def clean_key(name):
    s = re.sub(r'\s*\(IPO\s*\)?[UOCCT]+\s*$', '', str(name), flags=re.I)
    s = re.sub(r'\s+ipo.*$', '', s, flags=re.I)
    return re.sub(r'[^a-z0-9]+', ' ', s.lower()).strip()


def fetch_retail_map(sess):
    rii_by_id, rii_by_name = {}, {}
    ts = int(now_ist().timestamp())

    # 1. Try InvestorGain's live subscription JSON API endpoints first
    api_urls = [
        f'https://webnodejs.investorgain.com/cloud/report/data-read/333/1/12/{now_ist().year}/{now_ist().year}-{str(now_ist().year + 1)[-2:]}/0/all?search=&v={ts}',
        f'https://www.investorgain.com/api/live-ipo-subscription-status/333/?v={ts}',
    ]
    for url in api_urls:
        try:
            res = sess.get(url, headers=HEADERS, timeout=15)
            if res.status_code == 200 and res.text.strip().startswith('{'):
                payload = res.json()
                rows = payload.get('reportTableData') or payload.get('data') or []
                for item in rows:
                    if not isinstance(item, dict):
                        continue
                    raw_name = BeautifulSoup(str(item.get('Name') or item.get('ipo_name') or ''), 'html.parser').get_text(' ', strip=True)
                    rii_raw = item.get('RII') or item.get('Retail') or item.get('rii') or item.get('retail')
                    val = parse_num(rii_raw)
                    if val is not None and raw_name:
                        k = clean_key(raw_name)
                        if k:
                            rii_by_name[k] = val
                    ipo_id = str(item.get('id') or item.get('ipo_id') or '').strip()
                    if ipo_id and val is not None:
                        rii_by_id[ipo_id] = val
                if rii_by_name:
                    return rii_by_id, rii_by_name
        except Exception:
            pass

    # 2. Fallback: HTML scrape with cache-busting query param
    try:
        sr = sess.get(f'https://www.investorgain.com/report/live-ipo-subscription-status/333/?_={ts}', headers=HEADERS, timeout=20)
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
                    k = clean_key(tds[0])
                    if k:
                        rii_by_name[k] = val
    except Exception:
        pass

    return rii_by_id, rii_by_name


def is_open_or_upcoming(close_str, list_str, row_text):
    low = row_text.lower()
    if any(t in low for t in ('sme', 'allotted', 'closed', 'listed')):
        return False
    today = now_ist().date()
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


def fetch_ipo_dataframe():
    sess = requests.Session()
    sess.mount('https://', HTTPAdapter(max_retries=Retry(total=3, backoff_factor=1)))
    ts = int(now_ist().timestamp())
    r = sess.get(f'https://www.investorgain.com/report/live-ipo-gmp/331/?_={ts}', headers=HEADERS, timeout=30)
    r.raise_for_status()
    soup = BeautifulSoup(r.text, 'html.parser')
    tables = soup.select('table')
    if not tables:
        return pd.DataFrame(), now_ist().strftime('%H:%M:%S IST'), f"Blocked or empty HTML from InvestorGain (HTTP {r.status_code})"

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
            name_clean = re.sub(r'\s*\(IPO\s*\)?[UOCCT]+\s*$', '', get(i_name)).strip()

            a = row.find('a', href=True)
            m_id = re.search(r'/(\d+)/?$', a['href']) if a else None
            name_key = clean_key(name_clean)

            retail_val = rii_by_id.get(m_id.group(1)) if m_id else None
            if retail_val is None:
                retail_val = rii_by_name.get(name_key)
            if retail_val is None:
                # Partial prefix match fallback (e.g., "atomberg technologies")
                for k, v in rii_by_name.items():
                    if k and (k in name_key or name_key in k):
                        retail_val = v
                        break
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
    return pd.DataFrame(rows), now_ist().strftime('%H:%M:%S IST'), None


st.title("📈 Mainboard IPOs & Retail Odds")
col1, col2 = st.columns([2, 1])
auto_refresh = col1.toggle("Auto-refresh (60s)", value=True)
manual_refresh = col2.button("🔄 Refresh Now")


def highlight_row(row):
    p = row['_profit_num']
    if p > 2000:
        return ['color: #ffffff; font-weight: bold; background-color: #1f2937'] * len(row)
    elif p >= 1000:
        return ['color: #22c55e; font-weight: 600'] * len(row)
    else:
        return ['color: #ef4444'] * len(row)


@st.fragment(run_every="60s" if auto_refresh else None)
def render_live_table():
    try:
        df, updated_at, err_msg = fetch_ipo_dataframe()
    except Exception as e:
        df, updated_at, err_msg = pd.DataFrame(), now_ist().strftime('%H:%M:%S IST'), str(e)

    st.caption(f"Last updated: {updated_at} • ★ Profit/Lot > ₹2,000")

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


if manual_refresh:
    st.rerun()

render_live_table()
