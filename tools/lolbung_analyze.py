#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""lolbung_analyze.py — 병합된 대화에서 단어 임베딩(문맥 유사도)을 만드는 2단계 스크립트.

역할
  msgs.pkl 을 읽어 토큰화하고, 같은 문맥에 함께 나오는 단어들을 세어(PPMI) 요인 분해(SVD)로
  단어당 96차원 벡터를 만든다. “롤붕맨틀” 게임의 힌트(유사도 100위 이웃)와 “나무위키” 문서의
  본문 수치({{n:..}}, {{spk:..}} 등)는 모두 이 결과물에서 나온다.

파이프라인 단계
  1) 카카오톡 PC 내보내기 파싱 또는 lolbung_merge.py 가 만든 병합 msgs.pkl 로드(LOL_MERGED=1)
  2) 개인정보 마스킹·제외 (전화번호/이메일/주소/계좌·긴 숫자열/URL → clean = None)
  3) 토큰화 (한국어 조사 휴리스틱 제거 + config/preserve.txt 보존어)
  4) 문맥 동시출현 (같은 메시지 + ⨁2 이웃 메시지, 3분 이내) → Shifted PPMI (α=0.75, shift=1) → Truncated SVD(기본 96d) → L2 정규화
  5) 통계 / 화자별 특징어(log-odds) / 후보 용어 집계 저장

입력 (환경변수로 경로를 바꿀 수 있음)
  msgs.pkl                (LOLBUNG_DATA_DIR; LOL_MERGED=1 이면 병합본을 읽는다)
  LOLBUNG_SRC_NEW         LOL_MERGED=0 일 때 읽을 2기 내보내기 .txt (기본: <데이터>/raw/era2_new.txt)
  config/preserve.txt     조사를 떼지 않고 그대로 둘 이름·밈 (LOLBUNG_CONFIG_DIR)
  config/extra_vocab.txt  문서빈도가 낮아도 사전에 넣을 단어

출력 (LOLBUNG_DATA_DIR)
  msgs.pkl           clean 이 붙은 메시지 목록(병합 모드에서는 입력과 같은 경로에 덮어씀)
  stats.json         방 통계·화자·시간대·월별·입출제 사전 크기·설명된 분산
  embeddings.npz     vocab, emb_int8(q), scale, df
  speaker_stats.json 화자별 특징어(log-odds)
  tokens_top.json    자주 쓰인 토큰 목록(검토용)
  df_all.json        토큰별 문서빈도(검토용)
  _svd_S.npy         특이값 96개(분산 검증용)

환경변수
  LOL_MERGED=1 (기본 0)  1이면 lolbung_merge.py 결과(msgs.pkl)를 입력으로 쓴다
  LOL_DIM=96              SVD 출력 차원
  LOL_MINDF=20            단어 사전 최소 문서빈도(어휘 7,211개 기준)

실행 예
  LOL_MERGED=1 LOLBUNG_DATA_DIR=./data python tools/lolbung_analyze.py
"""
import re, os, sys, json, math, pickle, datetime, collections
import numpy as np
from scipy import sparse
from scipy.sparse.linalg import svds

# ---------------------------------------------------------------- 경로 설정
# 기본값은 이 스크립트가 있는 tools/ 기준. 환경변수로 저장소 밖 경로도 가리킬 수 있다.
#   LOLBUNG_ROOT       저장소 루트 (기본: tools/의 부모 폴더)
#   LOLBUNG_DATA_DIR   중간 데이터 폴더 (기본: <ROOT>/data)
#   LOLBUNG_CONFIG_DIR 설정 파일 폴더 (기본: <TOOLS_DIR>/config)
TOOLS_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.environ.get('LOLBUNG_ROOT') or os.path.dirname(TOOLS_DIR)
OUT = os.environ.get('LOLBUNG_DATA_DIR') or os.path.join(ROOT, 'data')
CONFIG = os.environ.get('LOLBUNG_CONFIG_DIR') or os.path.join(TOOLS_DIR, 'config')
SRC = os.environ.get('LOLBUNG_SRC_NEW') or os.path.join(OUT, 'raw', 'era2_new.txt')
os.makedirs(OUT, exist_ok=True)

# ---------------------------------------------------------------- 카카오톡 내보내기 형식
# (lolbung_merge.py 와 같은 규칙 — LOL_MERGED=0 일 때만 직접 파싱한다)
HDR = re.compile(r'^(\d{4})년 (\d{1,2})월 (\d{1,2})일 (오전|오후) (\d{1,2}):(\d{2}), (.*)$')
DATEONLY = re.compile(r'^(\d{4})년 (\d{1,2})월 (\d{1,2})일 (오전|오후) (\d{1,2}):(\d{2})$')
MEDIA_ONLY = {'사진', '이모티콘', '동영상', '투표', '보이스룸', '오픈채팅'}

# ---------------------------------------------------------------- 민감정보 패턴
# 이 중 하나라도 걸린 메시지는 발췌문·임베딩에서 통째로 제외한다(clean = None).
#   1) 휴대폰       2) 이메일          3) 계좌/주소형 숫자열
#   4) 긴 숫자열   5) 도로명/지번 주소  6) 호수
SENS_PATTERNS = [
    re.compile(r'01[016789][-.\s]?\d{3,4}[-.\s]?\d{4}'),          # 휴대폰
    re.compile(r'[\w.+-]+@[\w-]+\.[\w.]+'),                        # 이메일
    re.compile(r'\d{2,4}[- ]\d{2,4}[- ]\d{2,6}'),                # 계좌/주소형 숫자열
    re.compile(r'\d{10,}'),                                        # 긴 숫자열
    re.compile(r'[가-힣]+(?:동|로|길)\s*\d+(?:-\d+)?\s*(?:번지)?\s*\d*호?'),  # 도로명/지번 주소 힌트
    re.compile(r'\d+호\b'),
]
URL_RE = re.compile(r'https?://\S+|www\.\S+')


def hour24(ampm, h):
    """카카오톡의 12시간 표기(오전/오후 + 시)를 24시간 숫자로 바꿈."""
    h = int(h)
    if ampm == '오전':
        return 0 if h == 12 else h
    return 12 if h == 12 else h + 12


def parse_chat():
    """단일 내보내기 .txt(SRC)를 파싱해 (머리 2줄, 메시지 리스트, 시스템 안내 리스트)를 돌려준다.
    LOL_MERGED=0 일 때만 쓰인다(기본 파이프라인은 lolbung_merge.py 병합본을 쓴다).
    """
    raw = open(SRC, encoding='utf-8-sig').read()
    lines = raw.splitlines()
    msgs, sys_msgs = [], []
    cur = None
    first_two = lines[:2]
    for ln in lines[3:]:
        m = HDR.match(ln)
        if m:
            rest = m.group(7)
            if ' : ' in rest:
                spk, msg = rest.split(' : ', 1)
                cur = {
                    'y': int(m.group(1)), 'mo': int(m.group(2)), 'd': int(m.group(3)),
                    'h': hour24(m.group(4), m.group(5)), 'mi': int(m.group(6)),
                    'spk': spk, 'msg': msg,
                }
                msgs.append(cur)
            else:
                sys_msgs.append(rest)
                cur = None
            continue
        if DATEONLY.match(ln) or ln.strip() == '':
            continue
        if cur is not None:
            cur['msg'] += '\n' + ln
        else:
            sys_msgs.append(ln)
    for m in msgs:
        m['ts'] = datetime.datetime(m['y'], m['mo'], m['d'], m['h'], m['mi'])
        m['date'] = f"{m['y']:04d}-{m['mo']:02d}-{m['d']:02d}"
        m['ym'] = f"{m['y']:04d}-{m['mo']:02d}"
    return first_two, msgs, sys_msgs


def sanitize(msg):
    """따옴표/용어 추출에 쓸 깨끗한 메시지. 민감정보 포함 시 None 반환."""
    s = msg
    for p in SENS_PATTERNS:
        if p.search(s):
            return None
    s = URL_RE.sub('', s)
    return s.strip()


# ---------------------------------------------------------------- 토큰화
# 1) 정규식으로 한글/영문/숫자 토큰만 뽑고(자모 단독 'ㅋㅋ'·'ㅠㅠ'는 제외, 길이 1 제외)
# 2) 소문자로 통일, 보존어(preserve.txt + extra_vocab.txt)는 조사를 떼지 않음
# 3) 그 외에는 긴 조사부터 제거(예: '해커톤에서' → '해커톤', '롤체를' → '롤체')
# 4) 불용어(STOPWORDS)와 어미로 끝나는 잡음(V_END)은 사전에서 제외
# 보존어(조사를 떼지 않을 단어): 이름/밈/고유명사 등은 config/preserve.txt + 자동 수집
PRESERVE_EXTRA = set()
for fn in [os.path.join(CONFIG, 'preserve.txt')]:
    p = fn
    if os.path.exists(p):
        for line in open(p, encoding='utf-8'):
            for w in line.split('#')[0].split():
                PRESERVE_EXTRA.add(w.lower())

PARTICLES = sorted([
    '에서는', '으로는', '한테는', '까지는', '부터는', '이라는', '이라고', '이라도', '이지만', '이니까',
    '이어야', '에서도', '으로도', '하고는', '이랑은', '한테서', '에서는', '이란', '라는', '이란걸',
    '에서', '으로', '한테', '부터', '까지', '이랑', '처럼', '보다', '만큼', '마다', '밖에', '조차',
    '이나', '이며', '이고', '이던', '인데', '이면', '이야', '까지도', '부터는', '하고', '께서', '에게',
    '은', '는', '이', '가', '을', '를', '에', '의', '로', '도', '만', '과', '와', '랑', '야', '아', 
], key=len, reverse=True)

# 토큰 정규식: 한글/영문/숫자 혼합, 자모 단독(ㅋㅋ 등)은 별도 처리
TOK_RE = re.compile(r'[가-힣A-Za-z][가-힣A-Za-z0-9]*')
JAMO_RE = re.compile(r'^[ㅋㅎㅠㅜㅇㄷㄱㄴㅁㅅㅂㅈㅗㅓㅏㅑㅕㅔㅐㅡㅣ]+$')

STOPWORDS_EXTRA = set('ts cm cum km kk ok hmm ㅋ ㅎ ㅠ ㅜ'.split())
V_END = re.compile(r'(어서|아서|해서|하고|하면|하니|하는|한테|지만|는데|니까|면서|다가|거나|거든|잖아|네요|어요|아요|해요|했어|했음|했고|했다|한다|하자|하네|해라|해줘|할게|할거|합니다|입니다|습니다|습니까|인가요|인데요|던데|을까|을게|겠음|겠다|었음|았음|였음|였다|었다|았다|같음|같다|같아|같은|때문|이라|라는|이라고|하지|해도|해야|나요|세요|시죠|신가요|다고|냐고|라고|거든요|잖아요|더라고|드라고|와서|가서|해줌|하셈|하삼|거임|거냐|누구임|누군데|머지요|뭐지요|하는거|하는게|하기|하지요|인듯|인거|할수|있음|없음|나옴|있어|없어|있네|없네|있고|없고|있으면|없으면|있는데|없는데|봤는데|왔는데|갔는데|하곤|하다가|하다|해본|해봄|해보|됨요|했지|하는지|인지|던가|는가|은가|을지|나봐|는걸|은걸|할걸|던걸)$')
STOPWORDS = set('''
그래 그리고 원래 요즘 제일 아니라 갑자기 어차피 많이 혹시 제발 같이 심지어 요새 저도 빨리 다른 자기 모두 존나 결국 실제 정도 오히려 전에 대신 서로 혼자 이후 직접 드디어 보통 대체 절대 진지하게 예전 가능 빼고 최근 한데 초반 이상 설마 아무 거기서 어떤 열심히 가장 냉정하게 올해 없는 내년 까지 가는 아닌데 자체 몰라 마라 년도 이번엔 현재 도대체 순간 중간 두개 얼마 항상 저때 네가 왤케 옛날 아는 맞네 알고 나중 저희 우린 이해 중에 사이 이가 이것 그것 저렇게 그런거 이런거 이사람 다들 너네 뭐가 좋은데 좋은 좋아하 빌었어 안경 두개 만원 다름 진짜 말고 보고 먹고 나랑 나한테 여기서 아래 빠진 동안 통해 위해 대해 통해 서로 뭐냐 머냐 뭐지 뭐임 어케 머임 어디 누가 누구 언제 얼마나 어떻게 왜냐하면 그니까 그러니까 그러면 그러면요 그럼요 그렇지 그러지 그렇다 그러다 이렇다 저렇다 아무리 비슷함 같음 모름 못함 안됨 안함 잘함 있음 없음 나옴 웃김 졸림 피곤함

근데 그냥 진짜 아니 이거 그거 저거 내가 니가 너가 제가 우리 저는 나는 전부 다 좀 잘 더 안 못 왜 뭐
지금 오늘 어제 내일 이게 그게 저게 그럼 그래서 그래도 그러면 그니까 그니까 이제 일단 아님 아니면 맞음
같은 같은데 그런 이런 저런 뭔가 무슨 뭐야 뭐냐 뭐임 뭔데 어떻게 어디 누가 누구 언제 얼마나 이번에 그러네
완전 너무 엄청 매우 아주 조금 살짝 그냥 막 다시 계속 자꾸 아직 이미 벌써 역시 사실 솔직히 약간 확실히
그렇게 이렇게 어떻게 그때 이땐 이걸 그걸 저걸 이건 그건 저건 이분 그분 저분 여기 거기 저기 이쪽 그쪽
하고 해서 하는 있는 있는데 있었는데 했는데 이번 저번 이따 금방 방금 아까 나중에 먼저 나도 너도
일단 아예 무조건 전혀 별로 거의 대충 대강 딱 막 쫌 넘 개 좀 더 못 또 및 등 것 수 때 분 명
하는데 그러던 하면 보면 이면 이라 면서 라고 때문 거든 듯 이나 마냥 처럼 만큼
'''.split())

# 조사 제거 + 기본 정규화
def norm_token(tok, preserve):
    """토큰 하나를 정규화한다. 자모 단독·한 글자·빈 토큰은 None, 보존어는 그대로, 나머지는 조사 제거."""
    t = tok.lower()
    if JAMO_RE.match(t):
        return None
    if len(t) < 2:
        return None
    if t in preserve:
        return t
    orig = tok
    for p in PARTICLES:
        if t.endswith(p) and len(t) - len(p) >= 2:
            stem = t[:-len(p)]
            if stem in preserve or len(stem) >= 2:
                t = stem
                break
    return t


def tokenize_messages(msgs):
    """보존어 집합과 원형(raw) 빈도표를 만든다.

    returns (preserve, raw_cnt) — 실제 토큰 목록 생성은 main() 에서 메시지 단위로 한다.
    """
    preserve = set(PRESERVE_EXTRA)
    raw_cnt = collections.Counter()
    # 1차: 원형 빈도 수집 (보존어 판단용)
    for m in msgs:
        s = m['msg']
        if s.strip() in MEDIA_ONLY or '메시지가 삭제되었습니다' in s or s.startswith('샵검색:'):
            continue
        s2 = URL_RE.sub(' ', s)
        if SENS_PATTERNS[0].search(s2) or SENS_PATTERNS[1].search(s2) or SENS_PATTERNS[3].search(s2):
            continue
        for t in TOK_RE.findall(s2):
            if JAMO_RE.match(t) or len(t) < 2:
                continue
            raw_cnt[t.lower()] += 1
    # 자주 쓰이는 원형(>=30회) 중 조사로 끝나지 않을 가능성이 큰 토큰을 보존어로 자동 등록
    for w, c in raw_cnt.items():
        if c >= 40 and len(w) >= 3 and w in preserve:
            continue
    return preserve, raw_cnt


def load_merged():
    """lolbung_merge.py 가 만든 병합 msgs.pkl (크사롤붕 23 [2020-08~2026-03] + 16 롤붕이들 24 [2026-09~12]) 로드."""
    msgs = pickle.load(open(os.path.join(OUT, 'msgs.pkl'), 'rb'))
    ms = json.load(open(os.path.join(OUT, 'merge_stats.json'), encoding='utf-8'))
    room = '크사롤붕 23 + 16 롤붕이들 24'
    first_two = [room, '병합 %s개 메시지 (%s ~ %s)' % (f"{len(msgs):,}", ms['merged']['first'], ms['merged']['last'])]
    return first_two, msgs, ['(병합) 시스템 안내 %d건' % ms['merged'].get('system_notices', 0)], ms['merged']['total_lines_ref'], ms


def main():
    """전체 퍼이프라인: 로드 → 표기 정리 → 토큰화 → 동시출현 → PPMI → SVD → 통계 저장."""
    USE_MERGED = os.environ.get('LOL_MERGED', '0') == '1'
    merge_info = None
    total_lines_override = None
    if USE_MERGED:
        first_two, msgs, sys_msgs, total_lines_override, merge_info = load_merged()
    else:
        first_two, msgs, sys_msgs = parse_chat()
    for m in msgs:
        m['clean'] = sanitize(m['msg'])
    print('parsed messages:', len(msgs), '| system notices:', len(sys_msgs), '| merged mode:', USE_MERGED)
    print('range:', msgs[0]['ts'], '~', msgs[-1]['ts'])
    pickle.dump(msgs, open(os.path.join(OUT, 'msgs.pkl'), 'wb'))

    preserve, raw_cnt = tokenize_messages(msgs)

    # ---- (A) 사전 구축: 문서빈도(df, 메시지 하나에 한 번만 세는 빈도)
    # 단어를 남기는 기준: df >= MIN_DF, 길이 2~9, 숫자만은 제외, 불용어·어미 미포함
    # extra_vocab.txt 단어는 df >= 2 이면 우선 포함한다.
    # ---- 토큰화 + 빈도
    docs = []            # list[list[str]] per kept message
    doc_meta = []        # (ts_index, spk)
    tok_cnt = collections.Counter()
    skipped = 0
    for i, m in enumerate(msgs):
        s = m['clean']
        if s is None:
            skipped += 1
            continue
        if m['msg'].strip() in MEDIA_ONLY or '메시지가 삭제되었습니다' in s or s.startswith('샵검색:'):
            skipped += 1
            continue
        toks = []
        for t in TOK_RE.findall(s):
            nt = norm_token(t, preserve)
            if nt is None or nt in STOPWORDS:
                continue
            toks.append(nt)
        if toks:
            docs.append(toks)
            doc_meta.append(i)
            tok_cnt.update(set(toks))   # 문서(메시지) 빈도
    json.dump(tok_cnt, open(os.path.join(OUT, 'df_all.json'), 'w', encoding='utf-8'), ensure_ascii=False)
    print('kept messages:', len(docs), 'skipped:', skipped)
    print('token types:', len(tok_cnt))

    # suspicious tokens: 1-2 char or digits
    noisy = re.compile(r'^[0-9]+$')
    # ---- 어휘 선정: 문서빈도 min_df
    df = tok_cnt
    for min_df in (5, 6, 7, 8, 10, 12, 15):
        n = sum(1 for w, c in df.items() if c >= min_df and not noisy.match(w) and len(w) <= 9)
        print('  min_df', min_df, '-> vocab', n)

    # 이전에 배포한 병합 모델과 같은 기준(min_df 20 → 사전 3,447개). 환경변수로 바꿀 수 있다.
    MIN_DF = int(os.environ.get('LOL_MINDF', 20))
    def is_junk(w):
        if noisy.match(w) or len(w) < 2 or len(w) > 9:
            return True
        if w in STOPWORDS or w in STOPWORDS_EXTRA:
            return True
        if V_END.search(w):
            return True
        # 1음절 어간 + 어미 (좋은/없는/아는/가는/먹는 등) 걸러내기
        WHITELIST2 = {'젠지', '공지', '최고', '화면', '순서', '마을', '가을', '바지', '의지', '억지', '반면', '로고', '커서', '경지', '사고', '모데', '선수', '근거'}
        if len(w) == 2 and w[-1] in '은는을를던면고게데지며서' and w not in WHITELIST2:
            return True
        return False
    extra_vocab = set()
    ep = os.path.join(CONFIG, 'extra_vocab.txt')
    if os.path.exists(ep):
        for line in open(ep, encoding='utf-8'):
            for w in line.split('#')[0].split():
                extra_vocab.add(w.lower())
    selected = [w for w, c in df.items() if c >= MIN_DF and not is_junk(w)]
    for w in extra_vocab:
        if w not in selected and df.get(w, 0) >= 2:
            selected.append(w)
    vocab_words = sorted(selected, key=lambda w: (-df[w], w))
    print('extra vocab included:', sorted(set(extra_vocab) & set(vocab_words)))
    vocab = {w: i for i, w in enumerate(vocab_words)}
    V = len(vocab_words)
    print('VOCAB', V)

    # ---- 문맥 동시출현 (같은 메시지 + 인접 ±2 메시지, 3분 이내)
    # 자기 메시지 안의 단어 쌍은 1.0, 바로 뒤 1~2번째 메시지의 단어는 0.5 가중치.
    # 시간이 3분 넘게 띄어진 메시지는 문맥으로 보지 않는다(방이 하루 종일 이어지므로).
    # 행(i) = 단어, 열(j) = 그 단어의 문맥에 같이 나온 단어.
    rows, cols, vals = [], [], []
    n = len(docs)
    toc = [msgs[doc_meta[i]]['ts'] for i in range(n)]
    WIN = 2
    MAXGAP = datetime.timedelta(minutes=3)
    SELF_W = 1.0
    NB_W = 0.5
    for i in range(n):
        # gather context tokens with weights
        ctx = collections.Counter()
        for w in docs[i]:
            if w in vocab:
                ctx[w] += SELF_W
        for j in range(i + 1, min(n, i + WIN + 1)):
            if toc[j] - toc[i] > MAXGAP:
                break
            for w in docs[j]:
                if w in vocab:
                    ctx[w] += NB_W
        for w in docs[i]:
            wi = vocab.get(w)
            if wi is None:
                continue
            for c, cw in ctx.items():
                rows.append(wi); cols.append(vocab[c]); vals.append(cw)
    print('cooc entries (with dup):', len(rows))

    # ---- Shifted PPMI (context distribution smoothing α=0.75, shift=1)
    # PPMI(w,c) = max(0, log( p(w,c) / (p(w) * p_α(c)) ) - 1)
    #  p_α(c) = count(c)^0.75 / Σcount(c')^0.75 — 고빈도 문맥어의 과도한 영향 축소
    #  -1 shift 로 한 번 우연히 같이 나온 쌍의 잡음을 걷어낸다.
    COO = sparse.coo_matrix((np.array(vals, dtype=np.float64), (rows, cols)), shape=(V, V)).tocsr()
    COO.sum_duplicates()
    print('cooc nnz:', COO.nnz)

    # ---- Shifted PPMI (context distribution smoothing alpha=0.75)
    total = COO.sum()
    row_sum = np.asarray(COO.sum(axis=1)).ravel()
    col_sum = np.asarray(COO.sum(axis=0)).ravel()
    alpha = 0.75
    col_pow = np.power(col_sum, alpha)
    col_pow_sum = col_pow.sum()

    COO_csr = COO.tocsr()
    def ppmi_rows():
        # compute in chunks
        out = sparse.lil_matrix((V, V), dtype=np.float32)
        return out
    # row-wise: pmi = log( (count/total) / ( (row_sum/total) * (col^alpha/col_pow_sum) ) )
    # compute sparse on stored entries
    indptr = COO_csr.indptr; indices = COO_csr.indices; data = COO_csr.data
    pmi_data = np.empty_like(data)
    log_total = math.log(total)
    for r in range(V):
        s, e = indptr[r], indptr[r + 1]
        if s == e: continue
        cidx = indices[s:e]
        vals_r = data[s:e]
        # p(w,c) / (p(w) * p_alpha(c))
        denom = (row_sum[r] / total) * (np.power(col_sum[cidx], alpha) / col_pow_sum)
        pmi = np.log((vals_r / total) / denom)
        pmi_data[s:e] = pmi
    SHIFT = 1.0
    ppmi_data = np.maximum(pmi_data - SHIFT, 0).astype(np.float32)
    PPMI = sparse.csr_matrix((ppmi_data, indices, indptr), shape=(V, V))
    PPMI.eliminate_zeros()
    print('PPMI nnz:', PPMI.nnz, 'density', PPMI.nnz / V / V)

    # ---- Truncated SVD (기본 96차원, LOL_DIM 으로 조절)
    # PPMI 행렬을 U·S·V^T 로 분해해 U·√S 를 단어 벡터로 쓴다(eigenweighted).
    # 벡터는 줄마다 L2 정규화 → 유사도는 단순 내적(코사인).
    DIM = int(os.environ.get('LOL_DIM', 96))
    print('SVD DIM:', DIM)
    rng = np.random.default_rng(42)
    v0 = rng.standard_normal(min(V, 1000)).astype(np.float32)
    v0 = np.resize(v0, V)
    U, S, VT = svds(PPMI.astype(np.float32), k=DIM, v0=v0, maxiter=200)
    order = np.argsort(-S)
    U, S = U[:, order], S[order]
    emb = U * np.sqrt(S)  # eigenweighted
    # L2 normalize
    norms = np.linalg.norm(emb, axis=1, keepdims=True)
    emb = emb / np.maximum(norms, 1e-9)
    print('SVD top sing:', np.round(S[:8], 2))
    # explain variance-ish
    total_var = float((PPMI.data ** 2).sum())
    captured = float((S ** 2).sum() / total_var)
    print('captured frac:', captured, '(%.2f%%)' % (captured * 100))
    if DIM >= 48:
        print('captured 48d (same corpus):', float((S[:48] ** 2).sum() / total_var))
    np.save(os.path.join(OUT, '_svd_S.npy'), S)

    # ---- int8 quantize
    # 줄마다 최대 절댓값을 127 스케일로 나눠 int8 로 압축하고, scale(대략 벡터 크기)을 따로 저장.
    # 사이트에서는 “równ q × scale → 다시 L2 정규화” 로 복원해 단일 HTML 에 심는다.
    per_row_max = np.abs(emb).max(axis=1, keepdims=True)
    scale = per_row_max / 127.0
    scale[scale == 0] = 1e-9
    q = np.clip(np.round(emb / scale), -127, 127).astype(np.int8)
    np.savez_compressed(os.path.join(OUT, 'embeddings.npz'),
                        q=q, scale=scale.astype(np.float32), vocab=np.array(vocab_words),
                        df=np.array([df[w] for w in vocab_words]))
    print('saved embeddings:', q.shape, 'bytes(q):', q.nbytes)

    # ---- sanity-check neighbors: 빌드 후 유사도 눈으로 확인하는 샘플
    def neighbors(w, topn=10):
        if w not in vocab:
            return None
        i = vocab[w]
        sims = emb @ emb[i]
        idx = np.argsort(-sims)[1:topn + 1]
        return [(vocab_words[j], round(float(sims[j]), 3)) for j in idx]

    for w in ['해커톤', '롤체', '신원준', '범인', '보안관', '치킨', '롤드컵', '페이커', '제우스', '배그', '엠컨',
              '롤붕이', '티원', '호날두', '동아리', '정모', '개추', '엄대엄', '녹음기', '습박', '줴줴이야', '장재우']:
        print('NN', w, '->', neighbors(w, 8))

    # ---- stats.json
    spk_cnt = collections.Counter(m['spk'] for m in msgs)
    hour_cnt = collections.Counter(m['h'] for m in msgs)
    wd_cnt = collections.Counter(m['ts'].weekday() for m in msgs)
    month_cnt = collections.Counter(m['ym'] for m in msgs)
    day_cnt = collections.Counter(m['date'] for m in msgs)
    nmedia = collections.Counter('사진' if m['msg'].strip() == '사진' else '이모티콘' if m['msg'].strip() == '이모티콘'
                                 else '동영상' if m['msg'].strip() == '동영상' else '기타' for m in msgs
                                 if m['msg'].strip() in MEDIA_ONLY)
    # ㅋㅋ count
    laugh_msgs = sum(1 for m in msgs if re.search(r'[ㅋ]{2,}', m['msg']))
    haha_msgs = sum(1 for m in msgs if re.search(r'[ㅎ]{2,}', m['msg']))
    cry_msgs = sum(1 for m in msgs if re.search(r'[ㅠㅜ]{2,}', m['msg']))
    q_msgs = sum(1 for m in msgs if '?' in m['msg'])
    sys_cnt = collections.Counter()
    for s in sys_msgs:
        if '초대' in s: sys_cnt['초대'] += 1
        elif '나갔' in s or '들어왔' in s: sys_cnt['입퇴장'] += 1
        elif '공지' in s: sys_cnt['공지'] += 1
        elif '닉네임' in s or '이름' in s: sys_cnt['이름변경'] += 1
        else: sys_cnt['기타'] += 1

    stats = {
        'room': first_two[0],
        'saved_at': first_two[1],
        'total_lines': total_lines_override if total_lines_override else sum(1 for _ in open(SRC, encoding='utf-8-sig')),
        'merged_mode': bool(USE_MERGED),
        'source_files': (['크사롤붕 23 카카오톡 대화 (2020-08-08 ~ 2026-03-15, 804,194개)',
                          '16 롤붕이들 24 카카오톡 대화 (2026-09-01 ~ 2026-12-23, 118,265개)'] if merge_info else ['16 롤붕이들 24 카카오톡 대화 (2026-09-01 ~ 2026-12-23)']),
        'merge_sources': ({'old': {k: merge_info['old'][k] for k in ('count', 'first', 'last', 'lines', 'active_days', 'speakers')},
                           'new': {k: merge_info['new'][k] for k in ('count', 'first', 'last', 'lines', 'active_days', 'speakers')},
                           'dups_skipped': merge_info['merged']['dups_skipped']} if merge_info else None),
        'total_messages': len(msgs),
        'system_notices': (merge_info['merged'].get('system_notices', 0) if merge_info else len(sys_msgs)),
        'system_breakdown': ({} if merge_info else dict(sys_cnt)),
        'date_start': msgs[0]['date'], 'date_end': msgs[-1]['date'],
        'active_days': len(day_cnt),
        'span_days': (msgs[-1]['ts'].date() - msgs[0]['ts'].date()).days + 1,
        'speaker_count': len(spk_cnt),
        'speakers': [{'name': k, 'count': v} for k, v in spk_cnt.most_common()],
        'hours': [hour_cnt.get(h, 0) for h in range(24)],
        'weekday': [wd_cnt.get(d, 0) for d in range(7)],
        'months': [{'ym': k, 'count': v} for k, v in sorted(month_cnt.items())],
        'top_days': [{'date': k, 'count': v} for k, v in day_cnt.most_common(10)],
        'media': dict(nmedia),
        'laugh_messages': laugh_msgs, 'haha_messages': haha_msgs, 'cry_messages': cry_msgs,
        'question_messages': q_msgs,
        'vocab_size': V, 'kept_messages': len(docs), 'min_df': MIN_DF,
        'embed_dim': DIM, 'captured_var': round(captured, 5), 'ppmi_nnz': int(PPMI.nnz),
        'captured_var_48': (round(float((S[:48] ** 2).sum() / total_var), 5) if DIM >= 48 else None),
        'svd_top_singular': [round(float(x), 2) for x in S[:8]],
        'gap_start': (merge_info['merged'].get('gap_start') if merge_info else None),
        'gap_end': (merge_info['merged'].get('gap_end') if merge_info else None),
        'gap_days': (merge_info['merged'].get('gap_days') if merge_info else None),
        'avg_msgs_per_active_day': round(len(msgs) / len(day_cnt), 1),
    }
    json.dump(stats, open(os.path.join(OUT, 'stats.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)

    # ---- tokens top (검토용)
    json.dump([[w, c] for w, c in tok_cnt.most_common(800)],
              open(os.path.join(OUT, 'tokens_top.json'), 'w', encoding='utf-8'), ensure_ascii=False)

    # ---- 화자별 특징어 (log-odds ratio with informative Dirichlet prior)
    # 메시지 단위 문서빈도로 화자별 단어 분포를 비교하고, a0=200 의 사전분포를 둔 log-odds 가중치로
    # “이 사람이 유독 많이 쓰는 말”을 골라 스킬 행 한정 상위 18개를 뽑는다.
    names = [s['name'] for s in stats['speakers']]
    spk_tok = {s: collections.Counter() for s in names}
    spk_msg = collections.Counter()
    for i, di in enumerate(doc_meta):
        spk = msgs[di]['spk']
        spk_msg[spk] += 1
        spk_tok[spk].update(set(docs[i]))
    total_tok = collections.Counter()
    for s in names: total_tok.update(spk_tok[s])
    N_total = sum(total_tok.values())
    # vocab universe for log odds: words with df>=6
    universe = [w for w, c in df.items() if c >= 6 and not noisy.match(w) and len(w) >= 2]
    a0 = 200.0
    spk_stats = {}
    for s in names:
        if spk_msg[s] < 100: continue
        logodds = []
        y_i = sum(spk_tok[s].values()); y_tot = N_total
        for w in universe:
            y_wi = spk_tok[s].get(w, 0)
            y_w = total_tok[w]
            a_w = a0 * y_w / y_tot
            lo = math.log((y_wi + a_w) / (y_i + a0 - y_wi - a_w)) - math.log((y_w - y_wi + a_w) / (y_tot - y_i + a0 - y_w + y_wi - a_w))
            v = a_w * lo * lo if lo > 0 else 0
            if lo > 0 and y_wi >= 5:
                logodds.append((w, round(lo, 2), y_wi, round(v, 1)))
        logodds.sort(key=lambda x: -x[3])
        spk_stats[s] = {'count': spk_msg[s], 'distinctive': logodds[:18]}
    json.dump(spk_stats, open(os.path.join(OUT, 'speaker_stats.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print('done')


if __name__ == '__main__':
    main()
