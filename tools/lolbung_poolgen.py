#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""lolbung_poolgen.py — 롤붕맨틀 출제 풀 500개를 미리보기/검토하는 보조 스크립트.

역할
  lolbung_build.py 안의 build_targets() 와 같은 규칙으로 Top-500 출제 풀을 다시 뽑아
  터미널에 번호·문서빈도(df)·사전 인덱스와 함께 출력하고, JSON 으로 저장한다.
  (실제 게임에 들어가는 풀은 빌드가 같은 로직으로 다시 만든다. 이 스크립트는 검토용.)

출제 풀 규칙
  1) lolbung_content.py 의 TARGET_POOL(방 로어 큐레이션 단어) 중 어휘에 있는 것 우선
  2) 남은 자리는 어휘 순서(df 내림차순)에서 채우되 config/v2_block.txt 의 제외 단어,
     길이 2~9 밖·숫자만·허용되지 않은 ASCII 단어는 거른다.
  3) 총 500개(중복 없음)

입력 (LOLBUNG_DATA_DIR, LOLBUNG_CONFIG_DIR)
  embeddings.npz (vocab, df)
  config/v2_block.txt
  lolbung_content.py (TARGET_POOL)

출력
  <데이터>/pool_v2_preview.json  — 고른 500단어 리스트
  (LOLBUNG_POOL_PREVIEW 로 경로를 바꿀 수 있음)

실행 예
  LOLBUNG_DATA_DIR=./data python tools/lolbung_poolgen.py
"""
import sys, os, re, json
import numpy as np

# ---------------------------------------------------------------- 경로 설정
# 기본값은 이 스크립트가 있는 tools/ 기준. 환경변수로 저장소 밖 경로도 가리킬 수 있다.
TOOLS_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.environ.get('LOLBUNG_ROOT') or os.path.dirname(TOOLS_DIR)
DATA = os.environ.get('LOLBUNG_DATA_DIR') or os.path.join(ROOT, 'data')
CONFIG = os.environ.get('LOLBUNG_CONFIG_DIR') or os.path.join(TOOLS_DIR, 'config')
POOL_OUT = os.environ.get('LOLBUNG_POOL_PREVIEW') or os.path.join(DATA, 'pool_v2_preview.json')
sys.path.insert(0, TOOLS_DIR)
import lolbung_content as C

# 영문/숫자만으로 된 단어 중 풀에 허용할 것 (나머지 ASCII 토큰은 오타·외부 밈 등 잡음으로 본다)
ASCII_OK = {'lck', 'lpl', 't1', 'ksa', 'goat'}


def load_block():
    """출제 풀에서 뺄 단어 목록(config/v2_block.txt, '#' 뒤는 주석)을 set 으로 읽는다."""
    bl = set()
    for line in open(os.path.join(CONFIG, 'v2_block.txt'), encoding='utf-8'):
        line = line.split('#')[0]
        bl.update(w.strip().lower() for w in line.split() if w.strip())
    return bl


def build_targets(vocab, df, size=500):
    """출제 풀 단어 목록을 고른다(위 모듈 설명의 규칙 1~3)."""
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
    # 1) 큐레이션(방 로어) 단어를 우선 포함
    for w in C.TARGET_POOL:
        w = w.lower()
        if w in idx and w not in seen:
            seen.add(w); pool.append(w)
    # 2) 문서빈도(df) 상위부터 필러 제외하고 채움
    for i, w in enumerate(vocab):
        if len(pool) >= size: break
        if w in seen or not ok(w): continue
        seen.add(w); pool.append(w)
    return pool


def main():
    e = np.load(os.path.join(DATA, 'embeddings.npz'), allow_pickle=True)
    vocab = [str(x) for x in e['vocab']]; df = [int(x) for x in e['df']]
    pool = build_targets(vocab, df, 500)
    idx = {w: i for i, w in enumerate(vocab)}
    print('POOL', len(pool))
    # df 순 정렬해서 출력
    s = sorted(pool, key=lambda w: idx[w])
    for k, w in enumerate(s):
        print(f"{k+1:3d} {w}({df[idx[w]]},#{idx[w]})", end='  ')
        if (k + 1) % 10 == 0: print()
    print()
    cutoff = max(idx[w] for w in pool)
    print('cutoff raw rank', cutoff, '->', vocab[cutoff], df[cutoff])
    os.makedirs(os.path.dirname(os.path.abspath(POOL_OUT)), exist_ok=True)
    json.dump(pool, open(POOL_OUT, 'w', encoding='utf-8'), ensure_ascii=False)


if __name__ == '__main__':
    main()
