#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""lolbung_merge.py — 카카오톡 PC 내보내기 2개를 하나의 대화로 병합하는 1단계 스크립트.

역할
  두 카카오톡 내보내기 텍스트를 파싱해 화자 표시명을 정식 이름으로 맞추고, 중복을 걸러
  시간순으로 합친 뒤 개인정보가 섞인 메시지를 걸러 낸 메시지 목록(msgs.pkl)을 만든다.
  - 1기 파일 「크사롤붕 23」 (2020-08-08 ~ 2026-03-15): 예전 「16 롤붕이들 23」 내보내기를 포함하는
    전체 아카이브라 예전 파일을 대체한다.
  - 2기 파일 「16 롤붕이들 24」 (2026-09-01 ~ 2026-12-23).
  - 두 파일 사이 2026-03-16 ~ 2026-08-31 (169일)은 내보내기가 없는 공백 기간이다.

입력 (환경변수로 경로를 바꿀 수 있음)
  LOLBUNG_SRC_OLD  1기 내보내기 .txt (기본: <데이터 폴더>/raw/era1_old.txt)
  LOLBUNG_SRC_NEW  2기 내보내기 .txt (기본: <데이터 폴더>/raw/era2_new.txt)
  내보내기 파일은 원본 채팅이므로 저장소에 올리지 않는다(개인정보).

출력 (LOLBUNG_DATA_DIR, 기본 <저장소>/data)
  msgs.pkl        메시지 dict 리스트. 각 항목: y, mo, d, h, mi, ts, date, ym, spk(정식 이름),
                  raw_spk(내보내기 원본 라벨), msg(원문), src('old'|'new'), clean(개인정보 제거본 또는 None)
  merge_stats.json  기간·건수·화자 매핑표 등 병합 통계

실행 예
  LOLBUNG_DATA_DIR=./data \
  LOLBUNG_SRC_OLD=./data/raw/era1_old.txt LOLBUNG_SRC_NEW=./data/raw/era2_new.txt \
  python tools/lolbung_merge.py
"""
import re, os, json, pickle, collections, datetime

# ---------------------------------------------------------------- 경로 설정
# 기본값은 이 스크립트가 있는 tools/ 기준. 환경변수로 저장소 밖 경로도 가리킬 수 있다.
#   LOLBUNG_ROOT       저장소 루트 (기본: tools/의 부모 폴더)
#   LOLBUNG_DATA_DIR   중간 데이터 폴더 (기본: <ROOT>/data)
TOOLS_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.environ.get('LOLBUNG_ROOT') or os.path.dirname(TOOLS_DIR)
OUT = os.environ.get('LOLBUNG_DATA_DIR') or os.path.join(ROOT, 'data')
SRC_OLD = os.environ.get('LOLBUNG_SRC_OLD') or os.path.join(OUT, 'raw', 'era1_old.txt')
SRC_NEW = os.environ.get('LOLBUNG_SRC_NEW') or os.path.join(OUT, 'raw', 'era2_new.txt')

# ---------------------------------------------------------------- 카카오톡 내보내기 형식
# 머리줄: "2024년 9월 25일 오후 11:02, 장동우 : 메시지" (날짜만 있는 구분 줄도 있다)
# 머리줄에 " : " 가 없으면 시스템 안내(초대·입장·이름 변경 등). 이어지는 줄은 직전 메시지의 본문.
HDR = re.compile(r'^(\d{4})년 (\d{1,2})월 (\d{1,2})일 (오전|오후) (\d{1,2}):(\d{2}), (.*)$')
DATEONLY = re.compile(r'^(\d{4})년 (\d{1,2})월 (\d{1,2})일 (오전|오후) (\d{1,2}):(\d{2})$')
MEDIA_ONLY = {'사진', '이모티콘', '동영상', '투표', '보이스룸', '오픈채팅'}

# ---------------------------------------------------------------- 개인정보 마스킹 패턴
# 이 패턴 중 하나라도 걸린 메시지는 발췌·임베딩에서 통째로 제외한다(clean = None).
#   1) 휴대폰 번호       2) 이메일            3) 계좌·주소형 숫자열
#   4) 10자리 이상 숫자  5) 도로명/지번 주소   6) "101호" 같은 호수
SENS_PATTERNS = [
    re.compile(r'01[016789][-.\s]?\d{3,4}[-.\s]?\d{4}'),          # 휴대폰 번호
    re.compile(r'[\w.+-]+@[\w-]+\.[\w.]+'),                        # 이메일
    re.compile(r'\d{2,4}[- ]\d{2,4}[- ]\d{2,6}'),                # 계좌번호·주소형 숫자열
    re.compile(r'\d{10,}'),                                        # 긴 숫자열
    re.compile(r'[가-힣]+(?:동|로|길)\s*\d+(?:-\d+)?\s*(?:번지)?\s*\d*호?'),  # 도로명/지번 주소
    re.compile(r'\d+호\b'),                                        # 호수
]
URL_RE = re.compile(r'https?://\S+|www\.\S+')                    # clean 에서 지우는 URL

# ---------------------------------------------------------------- 화자 표시명 정규화
# 1기(크사롤붕 23) 라벨 → 정식(2기) 표시명. 위키 문서 제목·발췌 배지가 2기 표시명을 쓰므로
# 기존(2기) 이름을 정식으로 삼는다. (예: 1기 '장동우' ↔ 2기 '1 장동우', '강규림' ↔ '15대표 노답')
CANON_OLD = {
    '장동우': '1 장동우',
    '허건(한양대)': '동우친구허건',
    '허건': '동우친구허건',
    '이학성': '크사 이학성',
    '옥영균': '크사 옥영균',
    '장재우': '장재우',
    '고민석': '고민석',
    '김영욱': '크사 김영욱',
    '정욱진': '1 정욱진',
    '김창회': '김창회',
    '신원준': '크사 신원준',
    '김민재': '크사 김민재',
    '강규림': '15대표 노답',
    '정세화': '크사 정세화',
    '최민영': '최민영',
    '채팅봇': '채팅봇',
    'ksa 16 박지호': '1 박지호',
    '최예찬': '최예찬',
    '김수효': '크사 김수효',
    '이상진': '이상진',
    '유호진': '유호진',
    '플레이봇': '플레이봇',
    '김지호': 'KSA 김지호',
    '정인수': '분해 정인수',
    '허승준': '1 허승준',
    '이진원': '1 이진원',
    'ksa 16 강래현': 'ksa 16 강래현',
    '송현태': '송현태',
    '서창근': '1 서창근',
    '유효곤': '1 유효곤',
    '롤피에스': '롤피에스',
    'ksa 16 김도현': 'ksa 16 김도현',
}
# 2기(16 롤붕이들 24) 라벨 → 정식 표시명 ('꿀건'은 허건의 별칭)
CANON_NEW = {
    '꿀건': '동우친구허건',
}


def hour24(ampm, h):
    """카카오톡의 12시간 표기(오전/오후 + 시)를 24시간 숫자로 바꾼다."""
    h = int(h)
    if ampm == '오전':
        return 0 if h == 12 else h
    return 12 if h == 12 else h + 12


def parse_text(path, label):
    """내보내기 .txt 한 파일을 읽어 (머리 2줄, 메시지 리스트, 시스템 안내 리스트, 전체 줄 수)를 돌려준다.

    label 은 각 메시지의 src 에 기록한다('old' = 1기, 'new' = 2기).
    헤더가 아닌 줄은 직전 메시지에 줄바꿈으로 이어 붙인다(멀티라인 메시지).
    첫 3줄(방 이름·저장 일시·빈 줄)은 건너뛰고, 파일은 UTF-8 BOM 허용(utf-8-sig).
    """
    raw = open(path, encoding='utf-8-sig').read()
    lines = raw.splitlines()
    msgs, sys_msgs = [], []
    cur = None
    head = [l for l in lines[:2] if l.strip()]
    for ln in lines[3:]:
        m = HDR.match(ln)
        if m:
            rest = m.group(7)
            if ' : ' in rest:
                spk, msg = rest.split(' : ', 1)
                cur = {
                    'y': int(m.group(1)), 'mo': int(m.group(2)), 'd': int(m.group(3)),
                    'h': hour24(m.group(4), m.group(5)), 'mi': int(m.group(6)),
                    'spk': spk, 'msg': msg, 'src': label,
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
    return head, msgs, sys_msgs, len(lines)


def sanitize(msg):
    """발췌·임베딩에 쓸 clean 텍스트. 개인정보 패턴에 걸리면 None, 아니면 URL만 지우고 strip."""
    s = msg
    for p in SENS_PATTERNS:
        if p.search(s):
            return None
    s = URL_RE.sub('', s)
    return s.strip()


def describe(ms):
    """한 기간의 메시지 목록에서 통계 요약(건수·기간·활동일·화자·월별·상위 화자)을 만든다."""
    dc = collections.Counter(m['date'] for m in ms)
    sp = collections.Counter(m['spk'] for m in ms)
    mm = collections.Counter(m['ym'] for m in ms)
    return {
        'count': len(ms), 'first': ms[0]['date'], 'last': ms[-1]['date'],
        'first_ts': str(ms[0]['ts']), 'last_ts': str(ms[-1]['ts']),
        'active_days': len(dc), 'speakers': len(sp),
        'months': [{'ym': k, 'count': v} for k, v in sorted(mm.items())],
        'top_speakers': sp.most_common(40),
    }


def main():
    """1기·2기 내보내기를 파싱 → 화자명 정규화 → 기간 간 중복 제거 → 시간순 정렬 → 저장."""
    os.makedirs(OUT, exist_ok=True)
    h_old, m_old, s_old, lines_old = parse_text(SRC_OLD, 'old')
    h_new, m_new, s_new, lines_new = parse_text(SRC_NEW, 'new')
    print('ERA1 head:', h_old)
    print('ERA1 msgs:', len(m_old), 'sys:', len(s_old), 'lines:', lines_old, 'range:', m_old[0]['ts'], '~', m_old[-1]['ts'])
    print('ERA2 head:', h_new)
    print('ERA2 msgs:', len(m_new), 'sys:', len(s_new), 'lines:', lines_new, 'range:', m_new[0]['ts'], '~', m_new[-1]['ts'])

    # 화자명 정규화 (원본 라벨은 raw_spk 에 남겨 둔다)
    unknown_old = sorted(set(m['spk'] for m in m_old) - set(CANON_OLD))
    unknown_new = sorted(set(m['spk'] for m in m_new) - set(CANON_NEW))
    print('ERA1 unmapped labels:', unknown_old, '| ERA2 renamed:', unknown_new)
    if unknown_old:
        raise SystemExit('unmapped ERA1 speaker labels: %r' % unknown_old)
    for m in m_old:
        m['raw_spk'] = m['spk']
        m['spk'] = CANON_OLD.get(m['spk'], m['spk'])
    for m in m_new:
        m['raw_spk'] = m['spk']
        m['spk'] = CANON_NEW.get(m['spk'], m['spk'])

    # ------------------------------------------------------------ 중복 제거 (파일 간)
    # 겹치는 기간이 있으면 같은 메시지가 양쪽 파일에 들어 있으므로, (ts, 정식 화자, msg) 키를
    # 1기에서 모아 두고 2기에서 그 키가 다시 나오면 버린다.
    # 같은 파일 안에서 같은 분에 똑같은 말을 두 번 보낸 것은 실제 대화이므로 그대로 보존한다.
    # (현재 두 파일은 기간이 겹치지 않아 dups_skipped = 0)
    old_keys = set((m['ts'], m['spk'], m['msg']) for m in m_old)
    merged = list(m_old)
    dup_new = 0
    for m in m_new:
        if (m['ts'], m['spk'], m['msg']) in old_keys:
            dup_new += 1
            continue
        merged.append(m)
    # 시간순 정렬(같은 분이면 1기 먼저). 모든 메시지에 개인정보 제거본 clean 을 붙인다.
    merged.sort(key=lambda m: (m['ts'], 0 if m['src'] == 'old' else 1))
    for m in merged:
        m['clean'] = sanitize(m['msg'])
    print('dups skipped (2기 중 1기와 겹침):', dup_new, '-> merged', len(merged), 'range:', merged[0]['ts'], '~', merged[-1]['ts'])

    # 파일 내부 중복 점검(참고용: 지우지 않고 세기만)
    def internal_dups(ms):
        c = collections.Counter((m['ts'], m['spk'], m['msg']) for m in ms)
        return sum(v - 1 for v in c.values() if v > 1)
    print('internal dup keys (같은 분·같은 화자·같은 내용, 실제 이중 발송 포함): era1', internal_dups(m_old), 'era2', internal_dups(m_new))

    # 겹치는 기간 확인
    o0, o1 = m_old[0]['ts'], m_old[-1]['ts']
    n0, n1 = m_new[0]['ts'], m_new[-1]['ts']
    overlap = (min(o1, n1) - max(o0, n0)).total_seconds() > 0
    gap_days = (n0.date() - o1.date()).days - 1

    pickle.dump(merged, open(os.path.join(OUT, 'msgs.pkl'), 'wb'))

    d_old = describe(m_old)
    d_new = describe(m_new)
    d_mer = describe(merged)
    # 주요 월 검증값 — 재빌드 시 건수가 달라지지 않았는지 눈으로 확인하는 기준값
    mm = dict((x['ym'], x['count']) for x in d_mer['months'])
    checks = {'2024-10': 40445, '2024-12': 13073, '2025-01': 4678, '2024-09': 46320, '2025-11': 25903,
              '2026-01': 13624, '2026-02': 20005, '2026-03': 11943, '2026-09': 39201, '2026-12': 14492}
    print('month checks:', {k: (mm.get(k), v) for k, v in checks.items()})

    info = {
        'old': {'file': '크사롤붕 23 카카오톡 대화 (저장 2026-03-15) — 2020-08-08 ~ 2026-03-15, 구 「16 롤붕이들 23」 내보내기를 포함·대체',
                'head': h_old, 'lines': lines_old, 'system_notices': len(s_old), 'raw_speakers': len(set(m['raw_spk'] for m in m_old)),
                **d_old},
        'new': {'file': '16 롤붕이들 24 카카오톡 대화 (저장 2026-12-23)',
                'head': h_new, 'lines': lines_new, 'system_notices': len(s_new), 'raw_speakers': len(set(m['raw_spk'] for m in m_new)),
                **d_new},
        'merged': {**d_mer, 'dups_skipped': dup_new, 'overlap_period': overlap,
                   'total_lines_ref': lines_old + lines_new, 'system_notices': len(s_old) + len(s_new),
                   'gap_start': (o1.date() + datetime.timedelta(days=1)).isoformat(), 'gap_end': (n0.date() - datetime.timedelta(days=1)).isoformat(),
                   'gap_days': gap_days, 'span_days': (n1.date() - o0.date()).days + 1},
        'speaker_canon': {'old_map': CANON_OLD, 'new_map': CANON_NEW},
    }
    json.dump(info, open(os.path.join(OUT, 'merge_stats.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print(json.dumps({k: {kk: vv for kk, vv in v.items() if kk not in ('months', 'top_speakers', 'head')} for k, v in info.items() if k != 'speaker_canon'}, ensure_ascii=False, indent=1))
    print('merged speakers:', d_mer['top_speakers'][:20])
    print('months:', [(x['ym'], x['count']) for x in d_mer['months']])


if __name__ == '__main__':
    main()
