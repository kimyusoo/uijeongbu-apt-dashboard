"""data/raw/* + data/kapt_list.txt + data/kapt_detail.json -> dashboard/data.js
사용법: py scripts/build_data.py"""
import json, os, re, math, datetime, statistics
from collections import Counter, defaultdict
from difflib import SequenceMatcher

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.path.join(ROOT, 'data', 'raw')
ld = lambda p: json.load(open(p, encoding='utf-8'))

trade_raw, rent_raw = ld(os.path.join(RAW, 'trade.json')), ld(os.path.join(RAW, 'rent.json'))
stores, osm, rone = ld(os.path.join(RAW, 'stores.json')), ld(os.path.join(RAW, 'osm.json')), ld(os.path.join(RAW, 'rone.json'))
kapt_list = [l.strip().split('|') for l in open(os.path.join(ROOT, 'data', 'kapt_list.txt'), encoding='utf-8') if l.strip()]
# K-apt 상세: data/kapt_detail_src.tsv (탭 구분, 1행 헤더)
import csv
kapt_detail = {}
_tsv = os.path.join(ROOT, 'data', 'kapt_detail_src.tsv')
if os.path.exists(_tsv):
    for r in csv.DictReader(open(_tsv, encoding='utf-8'), delimiter='\t'):
        c = r.pop('code')
        for k in ['hh', 'm60', 'm85', 'm135', 'mover', 'pu', 'ps', 'elev', 'cctv']: r[k] = int(r[k] or 0)
        r['gfa'] = float(r['gfa'] or 0); kapt_detail[c] = r
manual_path = os.path.join(ROOT, 'data', 'manual_coords.json')
manual_coords = ld(manual_path) if os.path.exists(manual_path) else {}
num = lambda s: float(str(s).replace(',', '').strip() or 0)

# ---------- 1. 단지 마스터 (법정동+지번 기준) ----------
apts = defaultdict(lambda: {'names': Counter(), 'by': Counter(), 'road': Counter(), 'n': 0})
for src in (trade_raw, rent_raw):
    for rows in src.values():
        for r in rows:
            a = apts[(r['umdNm'], r['jibun'])]
            a['names'][r['aptNm']] += 1; a['by'][r.get('buildYear', '')] += 1; a['n'] += 1
            if r.get('roadnm'): a['road'][r['roadnm']] += 1
keys = sorted(apts, key=lambda k: -apts[k]['n'])
idx = {k: i for i, k in enumerate(keys)}

def norm(s):
    s = s.lower().replace('아파트', '').replace('의정부', '').replace('주상복합', '').replace('도시형생활주택', '')
    s = re.sub(r'[\s\(\)\[\]\-·.,]', '', s)
    return s.replace('e편한세상', 'e편한세상').replace('엔에이치에프', 'nhf')

def digits(s): return set(re.findall(r'\d+', s))

# ---------- 2. 좌표: 같은 지번 상가 → 같은 본번 상가 → OSM 이름 → 수동 ----------
by_addr, by_main = defaultdict(list), defaultdict(list)
for s in stores:
    a = (s.get('lnoAdr') or '').replace('경기도 의정부시 ', '')
    if not a or not s.get('lon'): continue
    p = (float(s['lat']), float(s['lon'])); by_addr[a].append(p)
    m = re.match(r'(\S+) (산?\d+)', a)
    if m: by_main[m.group(1) + ' ' + m.group(2)].append(p)
osm_named = [e for e in osm if e['tags'].get('name') and (e['tags'].get('building') == 'apartments' or e['tags'].get('landuse') == 'residential')]

def med(ps): return (statistics.median(p[0] for p in ps), statistics.median(p[1] for p in ps))

def locate(k, name):
    key = f'{k[0]} {k[1]}'
    if key in manual_coords: return tuple(manual_coords[key]), 'manual'
    if key in by_addr: return med(by_addr[key]), 'jibun'
    m = re.match(r'(산?\d+)', k[1])
    if m and f'{k[0]} {m.group(1)}' in by_main: return med(by_main[f'{k[0]} {m.group(1)}']), 'bonbun'
    n = norm(name); best, bs = None, 0
    for e in osm_named:
        on = norm(e['tags']['name'])
        if not on: continue
        sc = SequenceMatcher(None, n, on).ratio() + (0.25 if (n in on or on in n) and len(min(n, on, key=len)) >= 3 else 0)
        if digits(n) and digits(on) and digits(n) != digits(on): sc -= 0.4
        if sc > bs: best, bs = e, sc
    if best and bs >= 0.85: return (best['lat'], best['lon']), 'osm'
    return None, None

# ---------- 3. K-apt 단지코드 매칭 ----------
kapt_by_dong = defaultdict(list)
for code, nm, dong in kapt_list: kapt_by_dong[dong].append((code, nm))

def match_kapt(dong, name):
    n = norm(name); best, bs = None, 0
    for code, nm in kapt_by_dong.get(dong, []):
        kn = norm(nm)
        sc = SequenceMatcher(None, n, kn).ratio()
        if n and kn and (n in kn or kn in n): sc += 0.3
        dn, dk = digits(n), digits(kn)
        if dn and dk and not (dn & dk): sc -= 0.5
        if sc > bs: best, bs = (code, nm), sc
    return (best, round(bs, 2)) if best and bs >= 0.62 else (None, round(bs, 2))

APTS = []
for k in keys:
    a = apts[k]; name = a['names'].most_common(1)[0][0]
    by = a['by'].most_common(1)[0][0]
    (pos, how) = locate(k, name)
    km, sc = match_kapt(k[0], name)
    APTS.append({'id': idx[k], 'name': name, 'dong': k[0], 'jibun': k[1], 'by': int(by) if by.isdigit() else None,
                 'road': a['road'].most_common(1)[0][0] if a['road'] else '',
                 'lat': round(pos[0], 6) if pos else None, 'lon': round(pos[1], 6) if pos else None, 'geo': how,
                 'kapt': km[0] if km else None, 'kaptName': km[1] if km else None})

# ---------- 4. 거래 압축 ----------
T, RJ, RW = [], [], []
for ym, rows in trade_raw.items():
    for r in rows:
        if r.get('cdealType') == 'O': continue  # 해제(취소) 거래 제외
        d = int(r['dealYear']) * 10000 + int(r['dealMonth']) * 100 + int(r['dealDay'])
        T.append([idx[(r['umdNm'], r['jibun'])], d, round(num(r['excluUseAr']), 2), int(num(r['floor'])), int(num(r['dealAmount'])), 1 if r.get('dealingGbn') == '직거래' else 0])
for ym, rows in rent_raw.items():
    for r in rows:
        d = int(r['dealYear']) * 10000 + int(r['dealMonth']) * 100 + int(r['dealDay'])
        row = [idx[(r['umdNm'], r['jibun'])], d, round(num(r['excluUseAr']), 2), int(num(r['floor'])), int(num(r['deposit'])), int(num(r['monthlyRent'])), 1 if r.get('contractType') == '갱신' else 0]
        (RJ if row[5] == 0 else RW).append(row)
for L in (T, RJ, RW): L.sort(key=lambda x: -x[1])
maxd = max(T[0][1], RJ[0][1], RW[0][1])

# ---------- 5. Top10 후보 (대시보드와 동일 로직) ----------
def shift(d, months):
    y, m = d // 10000, d // 100 % 100
    m -= months
    while m <= 0: m += 12; y -= 1
    return y * 10000 + m * 100 + d % 100

PERIODS = [1, 3, 6, 12, 24]
def topn(rows, vi, since, n=10):
    best = {}
    for r in rows:
        if r[1] < since: continue
        if r[0] not in best or r[vi] > best[r[0]][vi]: best[r[0]] = r
    return [r[0] for r in sorted(best.values(), key=lambda r: -r[vi])[:n]]
union = set()
for p in PERIODS:
    s = shift(maxd, p)
    for rows, vi in ((T, 4), (RJ, 4), (RW, 5)): union |= set(topn(rows, vi, s))
# 건축연도 리스트 상위(거래 많은 신축) 일부도 상세 수집 대상에 포함
newest = sorted([a for a in APTS if a['by'] and a['by'] >= 2016], key=lambda a: -apts[keys[a['id']]]['n'])[:15]
union |= {a['id'] for a in newest}

# ---------- 6. 생활 인프라 / 상권 ----------
def dist(a, b, c, d):
    R = 6371000; p1, p2 = math.radians(a), math.radians(c)
    x = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(d - b) / 2) ** 2
    return 2 * R * math.asin(math.sqrt(x))

POI = defaultdict(list)  # cat -> [(name, lat, lon)]
seen_station = {}
for e in osm:
    t = e['tags']; nm = t.get('name', ''); p = (e['lat'], e['lon'])
    if t.get('railway') in ('station', 'halt') or t.get('public_transport') == 'station':
        if not nm or '임시' in nm or '기지' in nm: continue
        nm2 = nm if nm.endswith('역') else nm + '역'
        POI['station'].append((nm2, *p))
    elif t.get('highway') == 'bus_stop': POI['bus'].append((nm or '버스정류장', *p))
    elif t.get('amenity') == 'school':
        c = 'elem' if '초등' in nm else 'middle' if '중학' in nm else 'high' if '고등' in nm else 'school'
        if nm: POI[c].append((nm, *p))
    elif t.get('amenity') in ('kindergarten', 'childcare'): POI['kinder'].append((nm or '유치원/어린이집', *p))
    elif t.get('amenity') in ('university', 'college') and nm: POI['univ'].append((nm, *p))
    elif t.get('amenity') == 'hospital' and nm: POI['hospital'].append((nm, *p))
    elif t.get('amenity') == 'library' and nm: POI['library'].append((nm, *p))
    elif t.get('amenity') in ('townhall', 'community_centre', 'police', 'fire_station', 'post_office') and nm: POI['public'].append((nm, *p))
    elif t.get('amenity') == 'bank' and nm: POI['bank'].append((nm, *p))
    elif t.get('shop') in ('department_store', 'mall') and nm: POI['dept'].append((nm, *p))
    elif t.get('shop') == 'supermarket' and nm: POI['mart_osm'].append((nm, *p))
    elif t.get('leisure') == 'park' and nm: POI['park'].append((nm, *p))
    elif t.get('leisure') in ('sports_centre', 'stadium') and nm: POI['sports'].append((nm, *p))
BIGMART = re.compile(r'(이마트|홈플러스|롯데마트|코스트코|하나로마트|트레이더스|농협|GS더프레시|롯데슈퍼|홈플러스익스프레스|노브랜드|이마트에브리데이|킴스클럽)')
for s in stores:
    if not s.get('lat'): continue
    p = (float(s['lat']), float(s['lon'])); nm = (s['bizesNm'] or '') + (' ' + s['brchNm'] if s.get('brchNm') else '')
    sc = s['indsSclsNm']
    if sc == '약국': POI['pharmacy'].append((nm, *p))
    elif sc == '슈퍼마켓' and BIGMART.search(nm): POI['mart'].append((nm, *p))
    elif sc in ('내과/소아과 의원', '치과의원', '한의원', '외과 의원', '피부/비뇨기과 의원', '이비인후과 의원', '안과 의원', '산부인과 의원', '정형외과 의원', '정신건강의학과 의원', '일반 의원'): POI['clinic'].append((nm, *p))
for nm, la, lo in POI['mart_osm']:
    if BIGMART.search(nm): POI['mart'].append((nm, la, lo))
for nm, la, lo in POI['dept']: POI['mart'].append((nm, la, lo))

def nearest(cat, la, lo, n=3, maxd=3000, uniq=True):
    out, names = [], set()
    for nm, a, b in sorted(POI[cat], key=lambda q: dist(la, lo, q[1], q[2])):
        d = dist(la, lo, a, b)
        if d > maxd: break
        key = re.sub(r'\s', '', nm)[:8] if cat in ('mart', 'station') else nm
        if uniq and key in names: continue
        names.add(key); out.append([nm, int(d), round(a, 5), round(b, 5)])
        if len(out) >= n: break
    return out

def count_within(cat, la, lo, r): return sum(1 for nm, a, b in POI[cat] if dist(la, lo, a, b) <= r)

store_pts = [(s, float(s['lat']), float(s['lon'])) for s in stores if s.get('lat')]
LCLS = ['음식', '소매', '교육', '보건의료', '수리·개인', '예술·스포츠', '과학·기술', '부동산', '시설관리·임대', '숙박']

def infra_for(a):
    la, lo = a['lat'], a['lon']
    inf = {
        'station': nearest('station', la, lo, 3, 5000), 'bus': nearest('bus', la, lo, 3, 1000, uniq=False),
        'bus300': count_within('bus', la, lo, 300), 'mart': nearest('mart', la, lo, 4, 5000),
        'elem': nearest('elem', la, lo, 3), 'middle': nearest('middle', la, lo, 3), 'high': nearest('high', la, lo, 3),
        'kinder': nearest('kinder', la, lo, 3, 1500), 'univ': nearest('univ', la, lo, 2, 6000),
        'hospital': nearest('hospital', la, lo, 3, 5000), 'clinic500': count_within('clinic', la, lo, 500),
        'pharmacy': nearest('pharmacy', la, lo, 2, 1500), 'park': nearest('park', la, lo, 3, 2000),
        'library': nearest('library', la, lo, 2, 3000), 'public': nearest('public', la, lo, 4, 2000),
        'bank': nearest('bank', la, lo, 2, 2000), 'sports': nearest('sports', la, lo, 2, 3000),
    }
    # 상권
    near = []
    for s, sa, so in store_pts:
        if abs(sa - la) > 0.012 or abs(so - lo) > 0.015: continue
        d = dist(la, lo, sa, so)
        if d <= 1000: near.append((d, s))
    near.sort(key=lambda x: x[0])
    r300 = sum(1 for d, _ in near if d <= 300); r500 = [s for d, s in near if d <= 500]
    lc = Counter(s['indsLclsNm'] for s in r500); mc = Counter(s['indsMclsNm'].strip() for s in r500)
    sc = Counter(s['indsSclsNm'] for s in r500)
    key_cats = {k: sc.get(k, 0) for k in ['편의점', '카페', '슈퍼마켓', '입시·교과학원', '약국', '내과/소아과 의원', '치과의원', '미용실', '헬스장', '부동산 중개/대리업', '세탁소', '빵/도넛', '치킨', '독서실/스터디 카페']}
    com = {'r300': r300, 'r500': len(r500), 'r1k': len(near), 'lcls': [[k, lc.get(k, 0)] for k in LCLS],
           'mcls': mc.most_common(12), 'keys': key_cats,
           'list': [[s['bizesNm'] + (' ' + s['brchNm'] if s.get('brchNm') else ''), s['indsLclsNm'], s['indsSclsNm'], int(d), (s.get('flrNo') or ''), round(float(s['lat']), 5), round(float(s['lon']), 5)] for d, s in near[:60]]}
    return inf, com

INFRA, COMM = {}, {}
for a in APTS:
    if a['lat'] is None: continue
    INFRA[a['id']], COMM[a['id']] = infra_for(a)

# ---------- 7. 상세정보 부착 ----------
DETAIL = {}
for a in APTS:
    if a['kapt'] and a['kapt'] in kapt_detail: DETAIL[a['id']] = kapt_detail[a['kapt']]

# ---------- 8. 출력 ----------
out = {
    'generated': datetime.datetime.now().strftime('%Y-%m-%d %H:%M'), 'maxDate': maxd,
    'apts': APTS, 'trade': T, 'jeonse': RJ, 'wolse': RW, 'rone': rone,
    'infra': INFRA, 'comm': COMM, 'detail': DETAIL,
}
os.makedirs(os.path.join(ROOT, 'dashboard'), exist_ok=True)
with open(os.path.join(ROOT, 'dashboard', 'data.js'), 'w', encoding='utf-8') as f:
    f.write('window.DATA=' + json.dumps(out, ensure_ascii=False, separators=(',', ':')) + ';')

# ---------- 리포트 ----------
print('apts', len(APTS), 'geo', Counter(a['geo'] for a in APTS), 'kapt matched', sum(1 for a in APTS if a['kapt']))
print('trade', len(T), 'jeonse', len(RJ), 'wolse', len(RW), 'maxDate', maxd)
need = [APTS[i] for i in sorted(union)]
print('Top/신축 후보', len(need))
todo = sorted({a['kapt'] for a in need if a['kapt'] and a['kapt'] not in kapt_detail})
print('DETAIL_TODO', json.dumps(todo))
print('NO_KAPT', [(a['name'], a['dong']) for a in need if not a['kapt']])
print('NO_GEO', [(a['name'], a['dong'], a['jibun']) for a in need if a['lat'] is None])

print('size MB', round(os.path.getsize(os.path.join(ROOT, 'dashboard', 'data.js')) / 1e6, 2))
