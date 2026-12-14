"""원천 데이터 수집: 국토부 실거래(매매/전월세), 부동산원 R-ONE 지수, 소상공인 상가정보, OSM 생활인프라.
사용법: py scripts/collect_raw.py [시작YYYYMM] [종료YYYYMM]"""
import json, sys, time, urllib.request, urllib.parse, xml.etree.ElementTree as ET, datetime, os
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
cfg = json.load(open(os.path.join(ROOT, 'config.json'), encoding='utf-8'))
K, R, LAWD = cfg['DATA_GO_KR_KEY'], cfg['REB_KEY'], cfg['LAWD_CD']
OUT = os.path.join(ROOT, 'data', 'raw'); os.makedirs(OUT, exist_ok=True)

def fetch(url, tries=4, data=None):
    for i in range(tries):
        try:
            req = urllib.request.Request(url, data=data, headers={'User-Agent': 'apt-dashboard/1.0'})
            with urllib.request.urlopen(req, timeout=90) as r:
                return r.read().decode('utf-8', 'replace')
        except Exception as e:
            print('  retry', i + 1, e); time.sleep(2 + i * 3)
    raise RuntimeError('fetch failed: ' + url[:120])

def months(a, b):
    y, m = int(a[:4]), int(a[4:]); out = []
    while (y, m) <= (int(b[:4]), int(b[4:])):
        out.append('%04d%02d' % (y, m)); m += 1
        if m > 12: y, m = y + 1, 1
    return out

def molit(kind, ym):
    base = {'trade': 'https://apis.data.go.kr/1613000/RTMSDataSvcAptTrade/getRTMSDataSvcAptTrade',
            'rent': 'https://apis.data.go.kr/1613000/RTMSDataSvcAptRent/getRTMSDataSvcAptRent'}[kind]
    rows, page = [], 1
    while True:
        x = fetch(base + '?serviceKey=' + K + '&' + urllib.parse.urlencode({'LAWD_CD': LAWD, 'DEAL_YMD': ym, 'numOfRows': 1000, 'pageNo': page}))
        root = ET.fromstring(x)
        items = [{c.tag: (c.text or '').strip() for c in it} for it in root.iter('item')]
        rows += items
        total = int((root.findtext('.//totalCount') or '0'))
        if len(rows) >= total or not items: break
        page += 1
    return rows

def collect_molit(a, b):
    for kind in ('trade', 'rent'):
        path = os.path.join(OUT, kind + '.json')
        store = json.load(open(path, encoding='utf-8')) if os.path.exists(path) else {}
        for ym in months(a, b):
            rows = molit(kind, ym); store[ym] = rows
            print(kind, ym, len(rows))
        json.dump(store, open(path, 'w', encoding='utf-8'), ensure_ascii=False)

def collect_rone():
    tables = {'sale': 'A_2024_00045', 'jeonse': 'A_2024_00050', 'wolse': 'A_2024_00055'}
    res = {}
    for k, tid in tables.items():
        rows, p = [], 1
        while True:
            u = ('https://www.reb.or.kr/r-one/openapi/SttsApiTblData.do?KEY=' + R + '&Type=json&STATBL_ID=' + tid +
                 '&DTACYCLE_CD=MM&CLS_ID=520051&pIndex=%d&pSize=1000' % p)
            d = json.loads(fetch(u)).get('SttsApiTblData', [])
            if len(d) < 2: break
            rows += d[1]['row']
            if len(d[1]['row']) < 1000: break
            p += 1
        res[k] = sorted([[r['WRTTIME_IDTFR_ID'], round(float(r['DTA_VAL']), 3)] for r in rows if r.get('DTA_VAL') is not None])
        print('rone', k, len(res[k]), res[k][-1] if res[k] else None)
    json.dump(res, open(os.path.join(OUT, 'rone.json'), 'w', encoding='utf-8'), ensure_ascii=False)

def collect_stores():
    keep = ['bizesNm', 'brchNm', 'indsLclsNm', 'indsMclsNm', 'indsSclsNm', 'ldongNm', 'lnoAdr', 'rdnmAdr', 'bldNm', 'flrNo', 'lon', 'lat']
    rows, p = [], 1
    while True:
        u = ('https://apis.data.go.kr/B553077/api/open/sdsc2/storeListInDong?serviceKey=' + K +
             '&divId=signguCd&key=' + LAWD + '&type=json&numOfRows=1000&pageNo=%d' % p)
        d = json.loads(fetch(u)); body = d.get('body') or {}
        items = body.get('items') or []
        rows += [{k: it.get(k) for k in keep} for it in items]
        total = int(body.get('totalCount') or 0)
        print('stores page', p, len(rows), '/', total)
        if not items or len(rows) >= total: break
        p += 1
    json.dump(rows, open(os.path.join(OUT, 'stores.json'), 'w', encoding='utf-8'), ensure_ascii=False)

def collect_osm():
    # 의정부시 + 주변 여유 범위
    bbox = '37.66,126.98,37.80,127.13'
    q = f"""[out:json][timeout:180];
(
 node["railway"="station"]({bbox}); node["public_transport"="station"]({bbox}); node["railway"="halt"]({bbox});
 node["highway"="bus_stop"]({bbox});
 nwr["amenity"~"^(school|kindergarten|university|college|hospital|clinic|pharmacy|library|police|fire_station|post_office|townhall|community_centre|childcare|bank)$"]({bbox});
 nwr["shop"~"^(supermarket|department_store|mall)$"]({bbox});
 nwr["leisure"~"^(park|sports_centre|stadium)$"]["name"]({bbox});
 nwr["building"="apartments"]["name"]({bbox});
 nwr["landuse"="residential"]["name"]({bbox});
);
out center tags;"""
    for ep in ['https://overpass-api.de/api/interpreter', 'https://overpass.kumi.systems/api/interpreter']:
        try:
            x = fetch(ep, data=urllib.parse.urlencode({'data': q}).encode())
            d = json.loads(x); break
        except Exception as e:
            print('overpass fail', ep, e); d = None
    els = []
    for e in d['elements']:
        lat = e.get('lat') or (e.get('center') or {}).get('lat'); lon = e.get('lon') or (e.get('center') or {}).get('lon')
        if lat is None: continue
        els.append({'t': e['type'], 'lat': lat, 'lon': lon, 'tags': e.get('tags', {})})
    print('osm elements', len(els))
    json.dump(els, open(os.path.join(OUT, 'osm.json'), 'w', encoding='utf-8'), ensure_ascii=False)

if __name__ == '__main__':
    today = datetime.date.today()
    a = sys.argv[1] if len(sys.argv) > 1 else '%04d%02d' % (today.year - 2, today.month)
    b = sys.argv[2] if len(sys.argv) > 2 else '%04d%02d' % (today.year, today.month)
    collect_rone(); collect_osm(); collect_stores(); collect_molit(a, b)
    print('DONE')
