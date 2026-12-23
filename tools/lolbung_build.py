#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""lolbung_build.py — 데이터와 위키 원고를 하나의 단일 HTML(index.html)로 묶는 마지막 단계 스크립트.

역할
  lolbung_analyze.py 의 결과(임베딩·통계)와 lolbung_content.py 의 수작업 위키 문서·출제 풀을
  lolbung_template.html 의 자리표시자(__LOLBUNG_DATA__ 등)에 채워 넣어, 외부 자산 없이 동작하는
  단일 파일 사이트 “롤붕이 나무위키 + 롤붕맨틀”을 만든다.

입력 (LOLBUNG_DATA_DIR, LOLBUNG_CONFIG_DIR)
  msgs.pkl / stats.json / speaker_stats.json / embeddings.npz / merge_stats.json
  lolbung_content.py    위키 122개 문서 원고 + TARGET_POOL(큐레이션 출제 단어)
  lolbung_template.html 사이트 템플릿(HTML/CSS/JS, 게임 로직 포함)
  config/v2_block.txt   출제 풀 제외 목록(욕설·민감어·범용 필러·ASCII 잡음)

출력
  LOLBUNG_OUT_HTML (기본: <저장소>/index.html) — 배포되는 단일 HTML
  <데이터>/entry_preview.txt — 문서별 발췌 검수용 미리보기

환경변수
  LOLBUNG_OUT_HTML   출력 HTML 경로 (기본 <ROOT>/index.html)
  LOLBUNG_TEMPLATE   템플릿 HTML 경로 (기본 <TOOLS_DIR>/lolbung_template.html)

실행 예
  LOLBUNG_DATA_DIR=./data LOLBUNG_OUT_HTML=./index.html python tools/lolbung_build.py
"""
import sys, os, re, json, base64, pickle, collections, datetime, math
import numpy as np

# ---------------------------------------------------------------- 경로 설정
# 기본값은 이 스크립트가 있는 tools/ 기준. 환경변수로 저장소 밖 경로도 가리킬 수 있다.
#   LOLBUNG_ROOT       저장소 루트 (기본: tools/의 부모 폴더)
#   LOLBUNG_DATA_DIR   중간 데이터 폴더 (기본: <ROOT>/data)
#   LOLBUNG_CONFIG_DIR 설정 파일 폴더 (기본: <TOOLS_DIR>/config)
TOOLS_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.environ.get('LOLBUNG_ROOT') or os.path.dirname(TOOLS_DIR)
DATA = os.environ.get('LOLBUNG_DATA_DIR') or os.path.join(ROOT, 'data')
CONFIG = os.environ.get('LOLBUNG_CONFIG_DIR') or os.path.join(TOOLS_DIR, 'config')
TEMPLATE = os.environ.get('LOLBUNG_TEMPLATE') or os.path.join(TOOLS_DIR, 'lolbung_template.html')
OUT_HTML = os.environ.get('LOLBUNG_OUT_HTML') or os.path.join(ROOT, 'index.html')
sys.path.insert(0, TOOLS_DIR)
import lolbung_content as C

# ---------------------------------------------------------------- 발췌(인용) 필터
# 위키 문서의 “실제 발췌”로 쓸 수 있는 메시지는 깨끗하고 짧은 것만: 3~90자,
# 욕설·성적·정치적 표현(QUOTE_BLOCK)이나 URL 이 들어 있으면 뺀다.
MEDIA = {'사진', '이모티콘', '동영상', '투표'}
QUOTE_BLOCK = re.compile(
    r'똥싸|자위|섹스|고추|자지|보지|창녀|걸레|씹년|씹새|후장|항문|몰카|자살|죽어버|패드립|일베충|페미|과외순|성애|'
    r'ㅅㅂ|시발|씨발|존나|개좆|좆|좃|애미|에미|느금|한남|짱개|미성년자|초등학생|뺨|강간|성희롱|동성애|게이야|ㅋㅋㅅㅂ|'
    r'병신|패죽|뒤질|뒤져|ㅈㄴ|개새|새끼|멍청|죽이|때려|폭행|성폭|모텔|야동|김치녀|메갈|워마드|살인|'
    r'창년|꿀렁|오줌|방귀|변태|음란|발기|음경|보ㅈ|매수\(|법무부'
)
SAFE_URL = re.compile(r'https?://|www\.')


def load():
    """분석 결과 파일 4개(메시지·통계·화자특징어·임베딩)를 읽어 돌려준다."""
    msgs = pickle.load(open(os.path.join(DATA, 'msgs.pkl'), 'rb'))
    stats = json.load(open(os.path.join(DATA, 'stats.json'), encoding='utf-8'))
    ss = json.load(open(os.path.join(DATA, 'speaker_stats.json'), encoding='utf-8'))
    emb = np.load(os.path.join(DATA, 'embeddings.npz'), allow_pickle=True)
    return msgs, stats, ss, emb


def is_quote_ok(m):
    """이 메시지를 위키 발췌로 써도 되는지 판단한다. 부적절하거나 삭제 메시지·미디어는 None."""
    cl = m['clean']
    if cl is None:
        return None
    if m['msg'].strip() in MEDIA or '삭제되었습니다' in m['msg'] or m['msg'].startswith('샵검색:'):
        return None
    if QUOTE_BLOCK.search(cl) or SAFE_URL.search(cl):
        return None
    t = cl.replace('\n', ' / ').strip()
    if len(t) < 3 or len(t) > 90:
        return None
    return t


class Corpus:
    """원문 메시지(msgs)를 검색해 건수·기간·발췌를 세는 도우미."""
    def __init__(self, msgs):
        self.msgs = msgs
        self.lower = [m['msg'].lower() for m in msgs]
        self.cache = {}

    def match_idx(self, term):
        """term 을 포함하는 메시지 인덱스 목록. term 이 're:' 로 시작하면 정규식으로 찾는다."""
        key = term.lower()
        if key in self.cache:
            return self.cache[key]
        if key.startswith('re:'):
            pat = re.compile(key[3:])
            idx = [i for i, s in enumerate(self.lower) if pat.search(s)]
        else:
            idx = [i for i, s in enumerate(self.lower) if key in s]
        self.cache[key] = idx
        return idx

    def count(self, terms):
        """검색어(문자열 또는 리스트) 중 하나라도 포함된 메시지 수(합집합)."""
        if isinstance(terms, str):
            terms = [terms]
        s = set()
        for t in terms:
            s.update(self.match_idx(t))
        return len(s)

    def count_split(self, terms):
        """(구 23 시절 수, 신 24 시절 수) — 합집합 기준."""
        if isinstance(terms, str):
            terms = [terms]
        idx = set()
        for t in terms:
            idx.update(self.match_idx(t))
        o = sum(1 for i in idx if self.msgs[i].get('src') == 'old')
        return o, len(idx) - o

    def stats(self, terms):
        """검색어가 나온 메시지들의 건수·첫/마지막 날짜·최고 월·상위 화자를 돌려준다."""
        if isinstance(terms, str):
            terms = [terms]
        idx = sorted(set(i for t in terms for i in self.match_idx(t)))
        if not idx:
            return {'n': 0, 'first': '-', 'last': '-', 'peak': '-', 'peakN': 0, 'topspk': []}
        months = collections.Counter(self.msgs[i]['ym'] for i in idx)
        spk = collections.Counter(self.msgs[i]['spk'] for i in idx)
        peak, peakN = months.most_common(1)[0]
        return {
            'n': len(idx),
            'first': self.msgs[idx[0]]['date'],
            'last': self.msgs[idx[-1]]['date'],
            'peak': peak, 'peakN': peakN,
            'topspk': [[k, v] for k, v in spk.most_common(4)],
        }

    def quotes(self, terms, n=3, exclude=None):
        """terms 가 들어간 메시지 중 발췌로 적합한 것을 골라 n개를 고른다.

        점수: 길이 20자에 가깝고(너무 짧지도 길지도 않게), 검색어가 앞쪽에 있고,
        짧을수록·앞쪽 검색어일수록 높게 잡는다. 같은 문장은 건너뛰고 화자 한 명이
        한 번만 나오도록 배분한다.
        """
        if isinstance(terms, str):
            terms = [terms]
        idx = sorted(set(i for t in terms for i in self.match_idx(t)))
        cands = []
        for i in idx:
            m = self.msgs[i]
            t = is_quote_ok(m)
            if not t:
                continue
            if exclude and exclude.search(t):
                continue
            # 선호: 너무 짧지도 길지도 않게, 키워드가 앞쪽에
            L = len(t)
            score = -abs(L - 20) * 0.5
            pos = min([t.lower().find(x.lower()) for x in terms if x.lower() in t.lower()] or [99])
            score += max(0, 8 - pos * 0.1)
            score += min(6, len(t)) * 0.3
            # 앞쪽(우선순위 높은) 검색어가 포함된 발췌를 우대
            first_hit = next((k for k, x in enumerate(terms) if x.lower() in t.lower()), len(terms) + 2)
            score += max(0, 6 - first_hit) * 4.0
            if '\n' in m['msg']:
                score -= 4
            cands.append((score, i, t))
        cands.sort(key=lambda x: -x[0])
        out, seen_spk, seen_txt = [], collections.Counter(), set()
        for sc, i, t in cands:
            k = t[:18]
            if k in seen_txt:
                continue
            m = self.msgs[i]
            spk = m['spk']
            if seen_spk[spk] >= 1 and len(out) < n:
                continue
            seen_txt.add(k)
            seen_spk[spk] += 1
            out.append({
                'spk': spk, 'date': m['date'], 'time': f"{m['h']:02d}:{m['mi']:02d}",
                'text': t,
            })
            if len(out) >= n:
                break
        return out


COUNT_TERMS = {
    '서창근': '창근', '신원준': '원준', '옥영균': '영균', '장동우': '동우', '이학성': '학성', '최예찬': '예찬',
    '장재우': '재우', '동우친구허건': '허건', '정욱진': '욱진', '고민석': '민석', '15대표 노답': '노답',
    '한재혁': '재혁', '크사 김영욱': '영욱', '크사 정세화': '세화', '최민영': '민영', '1 박지호': '박지호',
    'KSA 김지호': '김지호', '크사 김수효': '수효',
    '그 외 멤버 (명예 멤버 포함)': ['김민재', '정인수', '함현수', '이진원', '유효곤', '김민수'],
    '톡방 단골 외부 인물': ['바운디녀', '오예진', '김중호', '김지희', '이서윤', '정나연', '오노아', '허성범', '허승준'],
    '2026 롤드컵': ['롤드컵', '월즈'],
    '육사시미 사건': '육사시미', '가로등 아래': '가로등', '정글 나피리 연구소': '나피리',
    '호날두·메시': ['호날두', 're:메시(?!지)'],
    '롤붕맨틀': ['롤붕맨틀', '롤맨틀', '꼬맨틀', '포맨틀', '맨틀'],
    '닉네임 접두어': '크사', '치킨 콜': '치킨', '"~를 욕해"': '욕해',
    '16 롤붕이들 23·24': ['롤붕이들', '톡방'],
    '원피스 칠무해': ['원피스', '칠무해', '이완코브'], '소년만화 티어표': ['소년만화', '귀칼', '진격거'],
    '대허수': ['대허수'], '쉬르디': ['쬬르디'],
    '파랑·빨강 버튼': ['파랑', '빨강'], '하이닉스 200만': ['하이닉스', '하닉'],
    '취업·대학원': ['취업', '대학원', '인턴', '알바', '졸업', '면접'],
    '공익·공군 (발공군)': ['공익', '공군', '훈련소', '제대', '발공군'],
    '카이스트·대전': ['카이스트', '대전'], '의대·국시': ['의대', '국시', '의사'],
    '수능': ['수능', '재수', '편입'], '주식': ['주식', '삼전', '하닉'],
    '메디컬 소개팅': ['소개팅'], '토트넘 더보기리그': ['토트넘', '더보기'], '제우스 이적': ['제우스'],
    '겨울정모': ['정모'], '롤내전': ['내전'], '일베': '일베', '홍어': '홍어', '하지흔': '하지흔',
    'KT 롤스터': ['re:(?<![a-z])kt(?![a-z])'], '발리에서 생긴 일': ['발리'], '쏠 톡방': ['쏠'],
    '메이플스토리': ['메이플'], '한화생명': ['한화'], '크샨테아크샨스웨인흐웨이': ['크샨테'],
    '롤붕맨틀': ['롤붕맨틀', '롤맨틀', '꼬맨틀', '포맨틀'],
    '플레이봇': '플레이봇', '롤피에스': '롤피에스', '이상진': '이상진', '유호진': '유호진',
    '허승준': '허승준', '초기 멤버': ['강래현', '송현태', '김도현', '이상진', '유호진'],
}


def make_renderer(corp, stats, msgs, pool_size):
    """문서 본문 템플릿 치환기.

    지원하는 자리표시자:
      {{n:검색어}}      → 검색어를 포함한 메시지 수 (합집합)
      {{first:..}} / {{peak:..}} → 첫 언급 날짜 / 가장 많이 언급된 월
      {{spk:표시명}}    → 해당 화자의 전체 메시지 수
      {{spkO:..}} / {{spkN:..}} → 1기(old) / 2기(new) 메시지 수
      {{spkrank:..}}    → 화자 메시지 순위
      {{stat:키}} / {{media:키}} / {{year:연도}} → stats.json 값 / 미디어 건수 / 연도별 건수
      {{pool_size}}, {{entry_count}}, {{date_start}}, {{date_end}}, {{gap_start}},
      {{gap_end}}, {{gap_days}} 와 파생 문장들({{yearly_line}}, {{months_top8}},
      {{topspk_line}}, {{peakhours_line}}, {{topdays_line}})
    """
    spk_all = collections.Counter(m['spk'] for m in msgs)
    spk_old = collections.Counter(m['spk'] for m in msgs if m['src'] == 'old')
    spk_new = collections.Counter(m['spk'] for m in msgs if m['src'] == 'new')
    rank = {k: i + 1 for i, (k, _) in enumerate(spk_all.most_common())}
    def fmt(n):
        return f"{int(n):,}"
    def stat(k):
        v = stats.get(k)
        if v is None: return '-'
        if isinstance(v, bool): return str(v)
        if isinstance(v, (int, float)):
            return fmt(v) if float(v).is_integer() else str(v)
        return str(v)
    months = stats['months']
    years = collections.Counter()
    for x in months: years[x['ym'][:4]] += x['count']
    yearly_line = ' · '.join(f"{y}년 {fmt(c)}개" for y, c in sorted(years.items()))
    months_top8 = ' · '.join(f"{x['ym']} {fmt(x['count'])}" for x in sorted(months, key=lambda x: -x['count'])[:8])
    topspk_line = ' · '.join(f"[[{x['name']}]] {fmt(x['count'])}" for x in stats['speakers'][:12])
    hours = stats['hours']
    hrs = sorted(range(24), key=lambda h: -hours[h])[:5]
    def h12(h): return ('오전 ' if h < 12 else '오후 ') + str(h % 12 or 12) + '시'
    peakhours_line = ' · '.join(f"{h12(h)}({fmt(hours[h])})" for h in hrs)
    topdays_line = ' · '.join(f"{d['date']}({fmt(d['count'])}개)" for d in stats['top_days'][:10])
    simple = {'yearly_line': yearly_line, 'months_top8': months_top8, 'topspk_line': topspk_line,
              'peakhours_line': peakhours_line, 'topdays_line': topdays_line,
              'pool_size': fmt(pool_size), 'entry_count': fmt(len(C.ENTRIES)),
              'date_start': stats['date_start'], 'date_end': stats['date_end'],
              'gap_start': stats.get('gap_start') or '-', 'gap_end': stats.get('gap_end') or '-',
              'gap_days': str(stats.get('gap_days'))}
    def render(p):
        if '{{' not in p: return p
        p = re.sub(r'\{\{n:([^}]+)\}\}', lambda m: str(corp.count(m.group(1))), p)
        p = re.sub(r'\{\{first:([^}]+)\}\}', lambda m: corp.stats(m.group(1))['first'], p)
        p = re.sub(r'\{\{peak:([^}]+)\}\}', lambda m: corp.stats(m.group(1))['peak'], p)
        p = re.sub(r'\{\{spkO:([^}]+)\}\}', lambda m: fmt(spk_old.get(m.group(1).strip(), 0)), p)
        p = re.sub(r'\{\{spkN:([^}]+)\}\}', lambda m: fmt(spk_new.get(m.group(1).strip(), 0)), p)
        p = re.sub(r'\{\{spkrank:([^}]+)\}\}', lambda m: str(rank.get(m.group(1).strip(), '-')), p)
        p = re.sub(r'\{\{spk:([^}]+)\}\}', lambda m: fmt(spk_all.get(m.group(1).strip(), 0)), p)
        p = re.sub(r'\{\{stat:([^}]+)\}\}', lambda m: stat(m.group(1).strip()), p)
        p = re.sub(r'\{\{media:([^}]+)\}\}', lambda m: fmt(stats['media'].get(m.group(1).strip(), 0)), p)
        p = re.sub(r'\{\{year:(\d{4})\}\}', lambda m: fmt(years.get(m.group(1), 0)), p)
        for k, v in simple.items():
            p = p.replace('{{' + k + '}}', v)
        return p
    return render


def build_entries(corp, emb_vocab, render):
    """lolbung_content.py 의 ENTRIES 를 사이트용 JSON 문서 리스트로 가공한다.

    - 문단의 {{...}} 템플릿을 실제 수치로 치환
    - 녹음기 목록(lore) 항목마다 1기/2기 언급 횟수 계산
    - 실제 발췌(최대 3개)·관련 문서·유사도 보기용 단어(wikiWord) 부착
    반환: (entries, titles set, aliases dict)
    """
    titles = {e['title'] for e in C.ENTRIES}
    alias = dict(C.ALIASES)
    alias = {k: v for k, v in alias.items() if v in titles}
    for e in C.ENTRIES:
        for a in e.get('aliases', []):
            if a not in titles:
                alias.setdefault(a, e['title'])

    def resolve(name):
        if name in titles:
            return name
        if name in alias and alias[name] in titles:
            return alias[name]
        return None

    out = []
    for e in C.ENTRIES:
        ct = COUNT_TERMS.get(e['title'], e['title'])
        st = corp.stats(ct)
        # sections: substitute templates
        secs = []
        for sec in e['sections']:
            if 'lore' in sec:
                lore = []
                for item in sec['lore']:
                    text, matches = item[0], (item[1] or [])
                    o, nw = corp.count_split(matches) if matches else (0, 0)
                    lore.append({'t': text, 'n': o + nw, 'nOld': o, 'nNew': nw})
                secs.append({'h': sec['h'], 'lore': lore, 'note': sec.get('note', '')})
            else:
                ps = [render(p) for p in sec.get('p', [])]
                secs.append({'h': sec['h'], 'p': ps})

        # quotes
        qterms = e.get('quote_terms') or [e['title']]
        qs = corp.quotes(qterms, n=3)
        if len(qs) < 2:
            extra = corp.quotes(qterms + ([e['title']] if e['title'] not in qterms else []), n=3)
            seen = {q['text'][:18] for q in qs}
            for q in extra:
                if q['text'][:18] not in seen:
                    qs.append(q); seen.add(q['text'][:18])
                if len(qs) >= 3:
                    break

        # related
        rel = []
        seen = set()
        for r in e.get('related', []) or []:
            t = resolve(r)
            if t and t != e['title'] and t not in seen:
                seen.add(t); rel.append(t)

        # wiki-word (for 유사도 보기): title or alias that exists in vocab
        wiki_word = None
        for cand in [e['title']] + list(e.get('aliases', [])):
            if cand in emb_vocab:
                wiki_word = cand
                break
        if wiki_word is None:
            # try tokens inside title
            for tok in re.split(r'[\s·()]+', e['title']):
                if tok in emb_vocab:
                    wiki_word = tok; break

        infobox = [[k, render(v)] for k, v in (e.get('infobox') or [])]
        out.append({
            'id': e['id'], 'title': e['title'], 'cat': e['cat'], 'tagline': render(e.get('tagline', '')),
            'aliases': e.get('aliases', []), 'infobox': infobox,
            'sections': secs, 'quotes': qs, 'related': rel, 'wikiWord': wiki_word,
            'count': st['n'], 'first': st['first'], 'last': st['last'], 'peak': st['peak'],
            'topspk': st['topspk'], 'loreOwner': bool(e.get('lore_owner')),
        })
    return out, {t: t for t in titles}, alias


def build_speakers(corp, stats, ss):
    """상위 20명 화자 카드: 메시지 수, 특징어 8개, 대표 발췌 1개."""
    out = []
    for s in stats['speakers'][:20]:
        name = s['name']
        short = name.split()[-1]
        info = ss.get(name)
        dist = [d[0] for d in info['distinctive'][:8]] if info else []
        # 한 대표 발췌: distinctive 단어가 들어간 짧은 메시지
        qs = corp.quotes(dist[:5] or [short], n=1)
        out.append({
            'name': name, 'short': short, 'count': s['count'],
            'distinctive': dist, 'quote': qs[0] if qs else None,
        })
    return out


def hash32(s):
    """문자열 → 32비트 FNV-1a 해시(일일 정답 등 결정적 선택에 사용)."""
    h = 2166136261
    for ch in s:
        h ^= ord(ch)
        h = (h * 16777619) & 0xFFFFFFFF
    return h


POOL_SIZE = 500
ASCII_OK = {'lck', 'lpl', 't1', 'ksa', 'goat'}


def load_block():
    """출제 풀에서 뺄 단어 목록(config/v2_block.txt, # 뒤는 주석)을 읽는다."""
    bl = set()
    p = os.path.join(CONFIG, 'v2_block.txt')
    for line in open(p, encoding='utf-8'):
        line = line.split('#')[0]
        bl.update(w.strip().lower() for w in line.split() if w.strip())
    return bl


def build_targets(vocab, size=POOL_SIZE):
    """v2 출제 풀 500개를 고른다.

    규칙 (1) 방 로어 큐레이션 단어 C.TARGET_POOL 중 어휘에 있는 것부터 먼저 넣고,
           (2) 남은 자리는 어휘 순서(문서빈도 상위)에서 채우는데, 제외 규칙:
               - v2_block.txt 에 있는 단어(욕설·민감어·범용 필러·잡음)
               - 길이 2~9 밖, 숫자만, 그리고 ASCII_OK 에 없는 영문/숫자(오타·외부 밈 등)
           (3) 결과는 중복 없이 세트로 관리한다.
    """
    bl = load_block()
    idx = {w: i for i, w in enumerate(vocab)}
    ascii_re = re.compile(r'^[a-z0-9]+$')
    def ok(w):
        if w in bl: return False
        if len(w) < 2 or len(w) > 9: return False
        if w.isdigit(): return False
        if ascii_re.match(w) and w not in ASCII_OK: return False
        return True
    pool, seen = [], set()
    for w in C.TARGET_POOL:
        w = w.lower()
        if w in idx and w not in seen:
            seen.add(w); pool.append(w)
    for w in vocab:
        if len(pool) >= size: break
        if w in seen or not ok(w): continue
        seen.add(w); pool.append(w)
    return pool


def build_pool(corp, emb):
    """출제 풀 500개 각각에 대해 게임에 필요한 데이터를 만든다.

    - top15:  코사인 유사도(= 복원된 96d 단어벡터의 내적)가 높은순 15개 (sim 은 0~1, rank 는 1부터)
    - hints:  힌트1 용 — 상위 이웃 3개(주로 2~11위, 유사도 0.35 이상). 게임에서 표시하는 100위 제한은
              템플릿 JS 에서 처리하고, 여기에는 참고용 이웃만 들어 있다.
    - masked: 힌트용 발췌 — 정답 단어를 같은 길이의 ○로 가린 2개
    - df:     문서빈도 (출제 품질 검증용)

    vocab 는 df 내림차순이라 임베딩 행 번호순 = 사전 순서다.
    """
    vocab = list(emb['vocab'])
    idx = {w: i for i, w in enumerate(vocab)}
    q = emb['q'].astype(np.float32) * emb['scale']
    E = q / np.maximum(np.linalg.norm(q, axis=1, keepdims=True), 1e-9)
    pool_words = build_targets(vocab, POOL_SIZE)
    print('pool size', len(pool_words))

    # entry lookup for quotes: map word → entry
    title_to_id = {e['title']: e['id'] for e in C.ENTRIES}
    term_entry = {}
    for e in C.ENTRIES:
        for t in [e['title']] + list(e.get('aliases', [])):
            term_entry.setdefault(t, e['title'])

    pool = []
    for w in pool_words:
        i = idx[w]
        sims = E @ E[i]
        order = np.argsort(-sims)
        rank = np.empty(len(vocab), dtype=np.int32)
        rank[order] = np.arange(len(vocab))
        # hints: 상위 이웃 3개 (rank 2~6)
        hints = []
        for j in order[1:12]:
            if len(hints) >= 3: break
            sim = float(sims[j])
            if sim < 0.35: break
            hints.append({'w': vocab[j], 'sim': round(sim, 5), 'rank': int(rank[j]) + 1})
        # 유사 단어 top15
        top = [{'w': vocab[j], 'sim': round(float(sims[j]), 5), 'rank': k + 1} for k, j in enumerate(order[1:16])]
        # 실제 발췌: 위키 문서가 있으면 그 문서 quotes 사용
        qs, entry_id = [], None
        t = term_entry.get(w)
        if t:
            entry_id = title_to_id.get(t)
        if not qs:
            qs = corp.quotes([w], n=2)
        # 마스킹된 힌트용 발췌
        masked = []
        for qq in qs[:2]:
            masked.append({'spk': qq['spk'], 'date': qq['date'], 'text': qq['text'].replace(w, '○' * len(w))})
        pool.append({'w': w, 'hints': hints, 'top': top, 'quotes': qs[:2], 'masked': masked, 'entryId': entry_id,
                     'df': int(emb['df'][i])})
    return pool


def main():
    """전체 빌드: 데이터 로드 → 문서·화자·풀 생성 → 템플릿에 데이터와 상수 주입 → index.html 기록."""
    msgs, stats, ss, emb = load()
    corp = Corpus(msgs)
    emb_vocab = set(map(str, emb['vocab']))
    render = make_renderer(corp, stats, msgs, POOL_SIZE + 100)
    entries, titles, alias = build_entries(corp, emb_vocab, render)
    speakers = build_speakers(corp, stats, ss)
    pool = build_pool(corp, emb)
    render = make_renderer(corp, stats, msgs, len(pool))
    entries, titles, alias = build_entries(corp, emb_vocab, render)

    print('entries', len(entries), 'quotes total', sum(len(e['quotes']) for e in entries))
    # review dump
    with open(os.path.join(DATA, 'entry_preview.txt'), 'w', encoding='utf-8') as f:
        for e in entries:
            f.write(f"\n=== {e['title']} [{e['cat']}] n={e['count']} wikiWord={e['wikiWord']}\n")
            for q in e['quotes']:
                f.write(f"  [{q['date']} {q['spk']}] {q['text']}\n")
    budget = sum(len(q['text']) for e in entries for q in e['quotes'])
    print('quotes chars', budget)

    # -- 임베딩을 base64 int8 바이트로 묶어 HTML 에 심는다(96차원 × 7,211단어 ≈ 0.7MB).
    #    단어 순서는 vocab, 줄별 크기는 scale 로 가리킨다(자바스크립트에서 복원).
    q = emb['q'].astype(np.int8)
    b64 = base64.b64encode(q.tobytes()).decode('ascii')
    scale = [round(float(x), 6) for x in emb['scale'].ravel()]
    vocab = [str(w) for w in emb['vocab']]
    df = [int(x) for x in emb['df']]

    data = {
        'stats': stats,
        'cats': ['인물', '용어·밈', '사건·화제', '롤·게임', '줄임말·드립'],
        'entries': entries,
        'aliases': alias,
        'speakers': speakers,
        'vocab': vocab, 'df': df, 'scale': scale, 'dim': int(q.shape[1]),
        'emb': b64,
        'pool': pool,
        'meta': {
            'built': '2026-12-23',
            'source': '크사롤붕 23 (2020-08-08~2026-03-15) + 16 롤붕이들 24 (2026-09-01~2026-12-23) 병합',
            'total_lines': stats['total_lines'], 'total_messages': stats['total_messages'],
            'vocab_size': len(vocab), 'pool_size': len(pool), 'entry_count': len(entries),
            'embed_dim': int(q.shape[1]), 'min_df': stats.get('min_df'), 'captured_var': stats.get('captured_var'),
            'pool_rule': '문서빈도 상위 500개(방 로어 단어 우선 포함, 필러·욕설·민감어 제외)',
        },
    }
    tpl = open(TEMPLATE, encoding='utf-8').read()
    payload = json.dumps(data, ensure_ascii=False, separators=(',', ':'))
    # 정적 문구의 숫자들도 데이터에서 채운다
    def n(x): return f"{int(x):,}"
    ms = json.load(open(os.path.join(DATA, 'merge_stats.json'), encoding='utf-8'))
    tok = {
        '__TOTAL_MSGS__': n(stats['total_messages']), '__TOTAL_LINES__': n(stats['total_lines']),
        '__SPEAKER_COUNT__': str(stats['speaker_count']), '__ACTIVE_DAYS__': n(stats['active_days']),
        '__SPAN_DAYS__': n(stats['span_days']), '__GAP_DAYS__': str(stats.get('gap_days')),
        '__GAP_START_DOT__': (stats.get('gap_start') or '').replace('-', '.'), '__GAP_END_DOT__': (stats.get('gap_end') or '').replace('-', '.'),
        '__DATE_START_DOT__': stats['date_start'].replace('-', '.'), '__DATE_END_DOT__': stats['date_end'].replace('-', '.'),
        '__DATE_START__': stats['date_start'], '__DATE_END__': stats['date_end'],
        '__ERA1_MSGS__': n(ms['old']['count']), '__ERA2_MSGS__': n(ms['new']['count']),
        '__ERA1_LINES__': n(ms['old']['lines']), '__ERA2_LINES__': n(ms['new']['lines']),
        '__ERA1_DAYS__': n(ms['old']['active_days']), '__ERA2_DAYS__': n(ms['new']['active_days']),
        '__ERA1_START_DOT__': ms['old']['first'].replace('-', '.'), '__ERA1_END_DOT__': ms['old']['last'].replace('-', '.'),
        '__ERA2_START_DOT__': ms['new']['first'].replace('-', '.'), '__ERA2_END_DOT__': ms['new']['last'].replace('-', '.'),
        '__VOCAB_SIZE__': n(len(vocab)), '__POOL_SIZE__': str(len(pool)), '__ENTRY_COUNT__': str(len(entries)),
        '__DIM__': str(int(q.shape[1])), '__KEPT_MSGS__': n(stats['kept_messages']),
        '__CAPTURED_PCT__': ('%.2f' % (stats.get('captured_var', 0) * 100)),
        '__MINDF__': str(stats.get('min_df')), '__GAP_START__': stats.get('gap_start') or '', '__GAP_END__': stats.get('gap_end') or '',
    }
    for k, v in tok.items(): tpl = tpl.replace(k, v)
    payload = payload.replace('</script>', '<\\/script>')   # 본문의 닫기는 스크립트 태그가 닫히지 않게 이스케이프
    html = tpl.replace('__LOLBUNG_DATA__', payload)
    out_path = OUT_HTML
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    open(out_path, 'w', encoding='utf-8').write(html)
    print('wrote', out_path, round(os.path.getsize(out_path) / 1024, 1), 'KB')


if __name__ == '__main__':
    main()
