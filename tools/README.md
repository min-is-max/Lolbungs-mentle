# tools/ — 롤붕이 나무위키 · 롤붕맨틀 파이프라인

카카오톡 PC 내보내기 파일 두 개를 넣으면, 저장소 루트의 `index.html`(단일 파일 사이트)이 나오는
4단계 파이프라인입니다. 모든 처리는 로컬에서 돌고 외부 서버로 데이터를 보내지 않습니다.

```
카톡 내보내기(.txt) ──▶ lolbung_merge.py ──▶ msgs.pkl ──▶ lolbung_analyze.py ──▶ embeddings.npz 등
                                                                     │
                          lolbung_content.py (위키 원고) ──┐        ▼
                          lolbung_template.html (사이트 틀) ─▶ lolbung_build.py ──▶ index.html
                                                                  ▲
                          config/v2_block.txt (출제 제외어) ────┘
```

| 단계 | 스크립트 | 하는 일 | 걸리는 시간(참고) |
|---|---|---|---|
| 1 | `lolbung_merge.py` | 두 내보내기 파싱 → 화자명 정규화 → 중복 제거 → 병합 | 10~30초 (원본 ~65 MB) |
| 2 | `lolbung_analyze.py` | 토큰화 → 동시출현 → PPMI → SVD 96차원 → 통계 | 수 분 |
| (보조) | `lolbung_poolgen.py` | 출제 풀 500개 미리보기(검토용) | 즉시 |
| 3 | `lolbung_build.py` | 데이터 + 원고 + 템플릿 → `index.html` 한 파일 | 1~2분 |

---

## 1. 입력 파일: 카카오톡 PC 내보내기

카카오톡 PC 클라이언트에서 대화방 → 메뉴 → **대화 내보내기 → 텍스트 파일**로 저장한 `.txt`를 씁니다.
(인코딩은 UTF-8, BOM 있어도 됨.)

### 1기 / 2기 두 파일

| 구분 | 원래 방 이름 | 기간 | 메시지 | 화자 | 줄 수 |
|---|---|---|---:|---:|---:|
| 1기 `era1_old.txt` | 크사롤붕 23 | 2020-08-08 ~ 2026-03-15 | 804,194 | 31 | 840,746 |
| 2기 `era2_new.txt` | 16 롤붕이들 24 | 2026-09-01 ~ 2026-12-23 | 118,265 | 24 | 121,037 |
| **병합** | — | 2020-08-08 ~ 2026-12-23 | **922,459** | **34** | 961,783 |

- 두 파일 사이 **2026-03-16 ~ 2026-08-31 (169일)** 은 내보내기 공백입니다(그 기간에 대화가 없었거나 저장본이 없음).
- 1기 파일은 예전 「16 롤붕이들 23」 내보내기(2024-09~)를 포함하는 전체 아카이브라, 구버전 파일은 더 쓰지 않습니다.
- 파일 이름은 자유입니다. `data/raw/era1_old.txt`, `data/raw/era2_new.txt` 로 두면 환경변수 없이 그대로 돌아갑니다.

> ⚠️ **이 내보내기 원본 파일은 절대 저장소에 커밋하지 마세요.** 방 이름·사람 이름·대화 원문이 전부 들어 있습니다.
> `data/` 폴더는 `.gitignore` 로 막혀 있습니다.

### 내보내기 형식 (파서가 기대하는 모양)

```
16 롤붕이들 24 카카오톡 대화          ← 1~2번째 줄(방 이름·저장 일시)은 건너뜀
저장한 날짜 : 2026-12-23 수요일
                                      ← 3번째 줄(빈 줄)부터 본문
2026년 12월 23일 오전 11:02, 최민영 : 안녕  ← 머리줄: "Y년 M월 D일 오전/오후 H:MM, 표시명 : 메시지"
2026년 12월 23일 오전 11:03, 최민영 : 사진  ← 미디어만 있는 메시지(사진·이모티콘·동영상·투표·보이스룸·오픈채팅)
2026년 12월 23일 오전 11:04, 최민영 : 첫 줄    ← 머리줄이 아닌 줄은 직전 메시지에 줄바꿈으로 붙는다(멀티라인)
둘째 줄
2026년 12월 23일 오전 11:05, 1 장동우님이 들어왔습니다.  ← " : "가 없으면 시스템 안내(초대·입퇴장·이름 변경)
2026년 12월 23일 오전 11:06                     ← 날짜만 있는 구분 줄(무시)
```

---

## 2. 빠른 실행 (처음부터 끝까지)

```bash
# 0) 준비
python3 -m venv .venv && source .venv/bin/activate
pip install -r tools/requirements.txt

# 1) 내보내기 파일을 data/raw/ 에 둔다 (커밋 금지!)
mkdir -p data/raw
cp "/경로/크사롤붕 23 카카오톡 대화.txt"  data/raw/era1_old.txt
cp "/경로/16 롤붕이들 24 카카오톡 대화.txt" data/raw/era2_new.txt

# 2) 병합 → 분석 → 빌드
python3 tools/lolbung_merge.py
LOL_MERGED=1 python3 tools/lolbung_analyze.py
python3 tools/lolbung_build.py            # → ./index.html

# (선택) 출제 풀 500개 미리보기
python3 tools/lolbung_poolgen.py
```

기본 경로는 스크립트 위치 기준입니다.

- 데이터(중간·출력물): `<저장소>/data/`
- 설정 파일: `<저장소>/tools/config/`
- 출력 HTML: `<저장소>/index.html`

### 환경변수 한눈에

| 변수 | 기본값 | 쓰는 스크립트 | 설명 |
|---|---|---|---|
| `LOLBUNG_ROOT` | `tools/`의 부모(저장소 루트) | 전부 | 루트를 통째로 바꾸고 싶을 때 |
| `LOLBUNG_DATA_DIR` | `<ROOT>/data` | 전부 | 중간 데이터·출력물 폴더 |
| `LOLBUNG_CONFIG_DIR` | `<TOOLS>/config` | analyze / build / poolgen | `preserve.txt`, `extra_vocab.txt`, `v2_block.txt` |
| `LOLBUNG_SRC_OLD` | `<DATA>/raw/era1_old.txt` | merge | 1기 내보내기 경로 |
| `LOLBUNG_SRC_NEW` | `<DATA>/raw/era2_new.txt` | merge / analyze | 2기 내보내기 경로 |
| `LOLBUNG_OUT_HTML` | `<ROOT>/index.html` | build | 출력 HTML 경로 |
| `LOLBUNG_TEMPLATE` | `<TOOLS>/lolbung_template.html` | build | 템플릿 경로 |
| `LOLBUNG_POOL_PREVIEW` | `<DATA>/pool_v2_preview.json` | poolgen | 풀 미리보기 JSON 경로 |
| `LOL_MERGED` | `0` | analyze | `1`이면 병합 `msgs.pkl`을 입력으로 사용(실전 파이프라인은 항상 `1`) |
| `LOL_DIM` | `96` | analyze | SVD 임베딩 차원 |
| `LOL_MINDF` | `20` | analyze | 단어 사전 최소 문서빈도(df) |

---

## 3. 스크립트별 상세

### 3.1 `lolbung_merge.py` — 병합

1. `parse_text()`: 내보내기 파일을 줄 단위로 읽어 `{y, mo, d, h, mi, ts, date, ym, spk, raw_spk, msg, src}` 생성.
   - `오전`/`오후` 12시간 표기를 24시간으로 변환.
   - 머리줄이 아닌 줄은 직전 메시지 본문에 붙임. ` : `가 없는 머리줄은 시스템 안내로 분리.
2. 화자명 정규화: 1기 라벨을 2기(정식) 표시명에 맞춤. 매핑표는 `CANON_OLD` / `CANON_NEW` 상수에 있음.
   - 예: `장동우 → 1 장동우`, `강규림 → 15대표 노답`, `허건(한양대) → 동우친구허건`, 2기 `꿀건 → 동우친구허건`
   - 1기에 매핑에 없는 라벨이 새로 생기면 에러로 멈춤 → `CANON_OLD`에 추가하세요.
3. 중복 제거: `(ts, 정식 화자, msg)` 키를 1기에서 모아 두고 2기에서 다시 보이면 버림(현재 두 파일은 기간이 안 겹쳐 0건).
   같은 파일 안에서 같은 분에 같은 말을 두 번 한 건 실제 대화로 보고 보존.
4. 시간순 정렬 후 모든 메시지에 `clean = sanitize(msg)` 부여(아래 4절).
5. `msgs.pkl`과 `merge_stats.json` 저장.

### 3.2 `lolbung_analyze.py` — 토큰화 · 임베딩 · 통계

**토큰화 (`norm_token`)**
- 정규식 `TOK_RE = [가-힣A-Za-z][가-힣A-Za-z0-9]*` 로 토큰만 추출.
- 자모만 있는 토큰(`ㅋㅋ`, `ㅠㅠ`)과 한 글자 토큰은 제외.
- 소문자로 통일.
- `config/preserve.txt` 의 보존어(이름·닉네임·밈·고유명사)는 조사를 떼지 않음.
- 그 외에는 `PARTICLES` 긴 조사부터 떼어 냄(예: `해커톤에서 → 해커톤`). 남은 어간이 2글자 이상일 때만.
- 불용어(`STOPWORDS`, `STOPWORDS_EXTRA`)와 어미형(`V_END`, 예: `~했음`, `~같아`), 1음절 어간+조사(예: `좋은`)는 사전에서 제외.

**사전 선정**
- 문서빈도 df = 그 단어가 한 번이라도 나온 **메시지 수**.
- `df >= LOL_MINDF`(기본 20), 길이 2~9, 숫자만 제외, 불용어·어미·잡음 제외 → **어휘 7,211개**.
- `config/extra_vocab.txt` 단어는 `df >= 2`만 되면 우선 포함.
- 어휘는 df 내림차순으로 정렬(인덱스 0이 가장 흔한 단어).

**동시출현 행렬**
- 문맥 창: 같은 메시지 안의 단어 + **뒤쪽 1~2개 메시지**(`WIN = 2`) 중 **3분(`MAXGAP`)** 이내인 것.
- 가중치: 자기 메시지 `SELF_W = 1.0`, 이웃 메시지 `NB_W = 0.5`. 시간이 3분 넘게 벌어지면 문맥으로 보지 않음.
- 92만 메시지 규모의 방에서도 메모리를 아끼려고 메시지를 순서대로 훑으며 쌍을 누적(희소행렬).

**Shifted PPMI**
```
PPMI(w,c) = max(0, log( p(w,c) / ( p(w) · p_α(c) ) ) − 1 )
p_α(c) = count(c)^0.75 / Σ count(c')^0.75        (α = 0.75, context distribution smoothing)
```
- 0.75 지수로 고빈도 문맥 단어의 과도한 힘을 낮추고, shift 1로 우연히 한 번 겹친 쌍의 잡음을 걷어 냄.

**Truncated SVD**
- `svds(PPMI, k = LOL_DIM)` (기본 96), 특이값 큰 순으로 정렬.
- 단어 벡터 = `U · √S` (eigenweighted), 줄마다 L2 정규화.
- **설명된 분산 17.23%** (96차원), 48차원이면 12.09%. 특이값 상위: 291.72, 183.10, 154.09, 140.06, 135.49, 133.42…
- **int8 양자화**: 줄마다 `q = round(emb / (max|emb|/127))`, `scale = max|emb|/127` 저장(0이면 1e-9).
  사이트에서는 `q × scale` 로 복원해 다시 L2 정규화 후 내적.

**기타 출력**
- `stats.json`: 방 통계(건수·기간·활동일·화자·시간대·요일·월별·상위 날짜·미디어·ㅋㅋ/ㅎㅎ/ㅠㅠ·물음표 메시지), 어휘 크기, 차원, 분산, 공백 기간.
- `speaker_stats.json`: 화자별 특징어 — 문서빈도 기준 log-odds ratio(informative Dirichlet prior `a0 = 200`), 100개 미만 화자는 제외, 상위 18개.
- `tokens_top.json`: 문서빈도 상위 800 토큰(검토용).
- `df_all.json`: 토큰별 문서빈도 전체.
- `_svd_S.npy`: 특이값 96개.

### 3.3 `lolbung_poolgen.py` — 출제 풀 미리보기 (검토용)

`lolbung_build.py`의 `build_targets()`와 같은 규칙으로 500개를 다시 뽑아 번호·df·사전 인덱스로 출력하고
`<data>/pool_v2_preview.json`에 저장. 게임 데이터에는 영향 없음.

**출제 풀 규칙 (Top-500)**
1. `lolbung_content.py` 의 `TARGET_POOL`(방 로어 큐레이션 단어 120개) 중 어휘에 있는 것을 먼저 넣는다.
2. 남은 자리는 어휘 순서(df 상위)에서 채운다. 제외 조건:
   - `config/v2_block.txt` 에 있는 단어 — 욕설·비속어·정치/지역 민감어·미디어 잡음·ASCII 잡음·범용 필러
   - 길이 2~9 밖, 숫자만, 또는 `ASCII_OK`(`lck lpl t1 ksa goat`)가 아닌 영문/숫자 토큰(오타·외부 밈 등)
3. 중복 없이 총 **500개**.

### 3.4 `lolbung_build.py` — 단일 HTML 빌드

1. `msgs.pkl`·`stats.json`·`speaker_stats.json`·`embeddings.npz` 로드.
2. `build_entries()`: `lolbung_content.py`의 문서 122개를 JSON 으로 가공.
   - 문단의 `{{n:검색어}}`, `{{spk:표시명}}`, `{{spkO:..}}`(1기), `{{spkN:..}}`(2기), `{{spkrank:..}}`,
     `{{stat:키}}`, `{{media:키}}`, `{{year:연도}}`, `{{first:..}}`, `{{peak:..}}`, `{{pool_size}}` 등 치환.
   - `lore` 항목(녹음기 목록 등)마다 1기/2기 언급 횟수 계산.
   - 실제 발췌: `quote_terms`로 검색해 3~90자이고 욕설/민감어/URL(`QUOTE_BLOCK`, `SAFE_URL`)이 없는 메시지 중
     길이 20자에 가깝고 검색어가 앞쪽인 것, 같은 문장 제외, 화자 한 명당 1개 제한으로 최대 3개.
   - 관련 문서(`related`)는 `ALIASES`·`aliases`로 제목을 해석해 링크.
   - `wikiWord`: 문서 제목/별칭 중 어휘에 있는 단어 → “유사도 보기”.
3. `build_speakers()`: 상위 20명 화자 — 메시지 수, 특징어 8개, 대표 발췌 1개.
4. `build_pool()`: 출제 풀 500개 각각에 대해
   - `top`: 유사도가 높은 **다른 단어** 15개 (1위가 가장 가까운 단어)
   - `hints`: 이웃 3개(전체 순위 2~11위, 유사도 0.35 이상만). 힌트1의 100위 단어는 템플릿 JS가 전체 사전에서 계산
   - `quotes`/`masked`: 발췌 2개(정답 단어를 같은 길이 `○`로 가린 판)
   - `df`, `entryId`(같은 이름의 위키 문서가 있으면)
5. 임베딩을 **base64 int8** 바이트로 바로 심는다(7,211 × 96 ≈ 692 KB → 압축 전 0.7 MB).
6. 템플릿의 수치 자리표시자(`__TOTAL_MSGS__`, `__VOCAB_SIZE__`, `__DIM__`, `__POOL_SIZE__` 등)와
   `__LOLBUNG_DATA__` 를 채워 저장.
   - 데이터 안의 `</script>` 는 `<\\/script>` 로 이스케이프.
   - **주의**: 템플릿 주석에 자리표시자 이름을 그대로 쓰면 치환되어 파일이 커집니다.

---

## 4. 개인정보 처리 규칙

`sanitize()`(merge·analyze 공통)는 다음 패턴 중 하나라도 걸린 메시지를 **통째로 제외**(`clean = None`)합니다.
발췌·임베딩·통계에서도 빠집니다.

| 종류 | 정규식(개요) |
|---|---|
| 휴대폰 번호 | `01[016789][-.\s]?\d{3,4}[-.\s]?\d{4}` |
| 이메일 | `[\w.+-]+@[\w-]+\.[\w.]+` |
| 계좌·주소형 숫자열 | `\d{2,4}[- ]\d{2,4}[- ]\d{2,6}` |
| 10자리 이상 숫자 | `\d{10,}` |
| 도로명/지번 주소 | `[가-힣]+(?:동\|로\|길)\s*\d+...` |
| 호수 | `\d+호\b` |

- 통과한 메시지에서도 URL(`https?://`, `www.`)은 지우고 앞뒤 공백만 남깁니다(`clean`).
- 빌드 단계에서 발췌로 쓰지 않는 기준(`QUOTE_BLOCK`)이 한 번 더 있습니다: 욕설·성적 표현·정치/지역 관련 등.
- **저장소에 올리지 않는 것**: 원본 내보내기 `.txt`, `msgs.pkl`, `stats.json`, `speaker_stats.json`,
  `merge_stats.json`, `embeddings.npz`, `df_*.json`, `tokens_top.json`, `entry_preview.txt`, 스크린샷, `data/`·`raw/`.
- 저장소에는 결과물 `index.html`(이미 이 규칙을 거쳐 공개된 내용), 파이프라인 코드, 위키 원고, 설정만 들어갑니다.
- 사이트는 `<meta name="robots" content="noindex,nofollow,noarchive">` 와 `robots.txt`(`Disallow: /`)로
  검색 엔진 노출을 막습니다. 링크를 아는 사람만 보는 용도입니다.
- 외부로 나가는 요청은 **오늘의 리더보드(textdb.online, 무료 공유 KV)** 하나뿐이며, 보내는 값은
  닉네임·시도 횟수·힌트 수·등록 시각뿐입니다. 리더보드를 안 쓰면 사이트는 완전히 오프라인으로 동작합니다.

---

## 5. 게임 규칙 (템플릿 `lolbung_template.html` 안)

- **오늘의 롤붕맨틀**: `hash32('lolbung-manjle-' + 오늘날짜(Asia/Seoul)) % 500` 으로 그날의 단어를 정합니다.
  특정 날짜는 `DAILY_OVERRIDES` (예: `'2026-12-23': '육사시미'`) 로 고정할 수 있습니다.
  날짜가 바뀌면 이전 날 기록(추측·힌트·리더보드 등록 상태)은 버립니다.
- **유사도 표시**: `sim = dot(vec(guess), vec(answer))` → `round(sim × 100, 2)`(소수 둘째 자리, 0~100%).
  표시 순위 = 자기 자신을 포함한 사전 전체 유사도 내림차순 위치(정답은 1위, 정답 바로 다음을 2위로 표시).
- **힌트 1**: 정답을 제외한 유사도 순위 100번째 단어와 그 유사도(%).
- **힌트 2**: 정답의 글자 수. 힌트는 최대 2개(`MAX_HINTS = 2`).
- **포기**: 정답 공개 + 가장 가까운 단어 TOP 15 + 실제 발췌. 포기한 판은 리더보드에 못 올라감.
- **리더보드**: 순위 정렬 (적은 시도 → 적은 힌트 → 먼저 등록한 순), 날짜별 키.

---

## 6. 트러블슈팅

| 증상 | 원인 / 해결 |
|---|---|
| `unmapped ERA1 speaker labels: [...]` | 1기 내보내기에 `CANON_OLD`에 없는 표시명이 있음. `lolbung_merge.py`의 `CANON_OLD`에 `'원래이름': '정식이름'`을 추가. |
| `FileNotFoundError: .../msgs.pkl` | `LOLBUNG_DATA_DIR`(또는 `LOL_MERGED=1`)를 확인. 먼저 `lolbung_merge.py`를 실행했는지 확인. |
| `ModuleNotFoundError: scipy` | `pip install -r tools/requirements.txt` |
| `UnicodeDecodeError` | 내보내기 파일이 UTF-8이 아님. 카카오톡 PC에서 텍스트(.txt)로 다시 내보내기. |
| 새벽/월초에 오늘의 단어가 이상하게 바뀜 | 날짜는 `Asia/Seoul` 기준. 오늘 날짜로 `DAILY_OVERRIDES`에 단어를 지정할 수 있음(사전에 있는 단어만 적용). |
| 빌드한 `index.html`이 예전과 다름 | 데이터·템플릿의 자리표시자 주석 문제입니다. 템플릿 주석에 `__…__` 이름을 쓰지 마세요. |
| 리더보드가 안 열림 | textdb.online은 무료 공유 저장소라 간헐적으로 느리거나 막힐 수 있음. 게임 진행은 로컬(localStorage)에 저장되므로 영향 없음. |
| SVD 결과가 조금 다름 | `svds` 초기 벡터를 `seed 42`로 고정했지만 SciPy/ARPACK 버전에 따라 특이값 순서·부호가 미세하게 달라질 수 있음. 유사도 순위는 거의 같음. |

---

## 7. 설정 파일

| 파일 | 내용 |
|---|---|
| `config/preserve.txt` | 조사를 떼지 않을 이름·닉네임·밈·고유명사 (한 줄에 여러 단어, `#` 뒤 주석) |
| `config/extra_vocab.txt` | df가 낮아도 사전에 넣을 단어(방 로어 단어 등) |
| `config/v2_block.txt` | 출제 풀에서 뺄 단어 — 욕설/비속어/민감어, 미디어·ASCII 잡음, 범용 필러 |

## 8. 위키 문서 추가하기

`lolbung_content.py` 의 `E(...)` 를 하나 추가하고 `lolbung_build.py` 를 다시 돌리면 됩니다.

```python
E(id='some-id', title='문서 제목', cat='용어·밈', aliases=['별칭'], tagline='한 줄 소개',
  infobox=[('톡방 표시명', '...')],
  sections=[S('개요', '문장 {{n:검색어}}개 언급... [[다른 문서]] 링크...')],
  quote_terms=['검색어'],
  related=['다른 문서'])
```

`cat` 은 `인물 / 용어·밈 / 사건·화제 / 롤·게임 / 줄임말·드립` 중 하나.
