# 롤붕이 나무위키 · 롤붕맨틀

카톡방 「크사롤붕 23」 · 「16 롤붕이들 24」 6년 치 대화 **922,459개 메시지**에서 만든 팬메이드 위키와
단어 유사도 게임(꼬맨틀류)입니다. 둘 다 **파일 하나(`index.html`)로 끝나는 정적 사이트**예요.

- 🎮 **롤붕맨틀** — 오늘의 단어를 맞히는 게임. 추측할 때마다 그 단어가 정답과 문맥이 얼마나 가까운지(0~100%) 보여 줍니다.
  힌트는 2단계: ① 유사도 100위 이웃 단어 ② 정답 글자 수.
- 📖 **롤붕이 나무위키** — 인물·용어·사건·롤·드립 문서 122개. 모든 수치는 실제 대화에서 자동으로 계산되고,
  본문에는 실제 발췌(욕설·민감어·URL 제외)가 붙습니다.

**라이브:** https://min-is-max.github.io/Serana_sim/lolbung/
(기존 사이트는 그대로 두고, 이 저장소는 소스·빌드 파이프라인·코드 공유용입니다.)

---

## 데이터 한눈에

| 항목 | 값 |
|---|---|
| 병합 메시지 | **922,459개** (2020-08-08 ~ 2026-12-23, 2,329일) |
| 1기 「크사롤붕 23」 | 804,194개 · 2020-08-08 ~ 2026-03-15 · 활동일 1,762 · 화자 31 |
| 2기 「16 롤붕이들 24」 | 118,265개 · 2026-09-01 ~ 2026-12-23 · 활동일 114 · 화자 24 |
| 공백 기간 | 2026-03-16 ~ 2026-08-31 (**169일** — 내보내기 없음) |
| 활동일 · 화자 | 1,876일 · 34명 (활동일 평균 491.7개) |
| 어휘(사전) | **7,211단어** (문서빈도 df ≥ 20) |
| 임베딩 | **96차원** (PPMI → Truncated SVD, 설명 분산 **17.23%**) |
| 출제 풀 | **500단어** |
| 위키 문서 | **122개** — 인물 27 · 용어·밈 37 · 사건·화제 25 · 롤·게임 25 · 줄임말·드립 8 |
| 미디어 메시지 | 사진 23,607 · 이모티콘 7,129 · 동영상 546 |

---

## 저장소 구조

```
README.md                    ← 이 파일
index.html                   ← 배포되는 단일 파일 사이트 (2.0 MB: 위키 + 게임 + 임베딩 96d 전부 포함)
robots.txt                   ← Disallow: / (검색 엔진 노출 차단)
.nojekyll                    ← GitHub Pages 가 Jekyll 없이 그대로 서빙하도록

tools/
  README.md                  ← 파이프라인 상세 문서 (입력 형식 · 파라미터 · 알고리즘 · 트러블슈팅)
  requirements.txt           ← numpy, scipy (analyze 만 필요)
  lolbung_merge.py           ← 1단계: 카톡 내보내기 2개 파싱·화자명 정규화·중복 제거·병합
  lolbung_analyze.py         ← 2단계: 토큰화 → 동시출현 → PPMI → SVD 96d → 통계
  lolbung_poolgen.py         ← (보조) 출제 풀 500개 미리보기
  lolbung_build.py           ← 3단계: 데이터 + 원고 + 템플릿 → index.html 한 파일
  lolbung_template.html      ← 사이트 틀 (HTML/CSS/JS, 게임 로직·리더보드·위키 화면)
  lolbung_content.py         ← 위키 문서 122개 원고 + TARGET_POOL (사람이 쓴 텍스트)
  config/
    preserve.txt             ← 조사를 떼지 않을 이름·밈·고유명사
    extra_vocab.txt          ← df가 낮아도 사전에 넣을 단어
    v2_block.txt             ← 출제 풀 제외 목록 (욕설·민감어·범용 필러·잡음)
```

### 파이프라인 한눈에

```
카톡 내보내기(.txt) × 2
      │  lolbung_merge.py        화자명 정규화 · 중복 제거 · 개인정보 제거(clean)
      ▼
data/msgs.pkl (922,459)
      │  lolbung_analyze.py      토큰화 → ±2 이웃(3분 이내) 동시출현 → Shifted PPMI(α=0.75, shift=1)
      │                           → SVD 96d → L2 정규화 → int8 양자화
      ▼
data/{embeddings.npz, stats.json, speaker_stats.json, merge_stats.json}
      │  lolbung_build.py        위키 122문서 · 화자 카드 · 출제 풀 500 (+lolbung_content.py, lolbung_template.html)
      ▼
index.html  (단일 파일 · 외부 자산 없음)
```

### 빠른 시작

```bash
pip install -r tools/requirements.txt

# 카카오톡 PC 내보내기(.txt) 두 개를 data/raw/ 에 둔다 (커밋 금지!)
mkdir -p data/raw
cp "/경로/크사롤붕 23 카카오톡 대화.txt"   data/raw/era1_old.txt
cp "/경로/16 롤붕이들 24 카카오톡 대화.txt" data/raw/era2_new.txt

python3 tools/lolbung_merge.py                  # → data/msgs.pkl
LOL_MERGED=1 python3 tools/lolbung_analyze.py   # → data/embeddings.npz, stats.json ...
python3 tools/lolbung_build.py                  # → index.html
```

경로는 전부 환경변수로 바꿀 수 있고(`LOLBUNG_DATA_DIR`, `LOLBUNG_CONFIG_DIR`, `LOLBUNG_OUT_HTML` 등),
기본값은 스크립트 기준 `tools/` · `data/` · 저장소 루트 `index.html` 입니다.
옵션·알고리즘·개인정보 규칙·트러블슈팅은 **[tools/README.md](tools/README.md)** 에 자세히 있습니다.

---

## 개인정보 · 공개 원칙

- **원본 채팅 파일과 중간 데이터(`data/`: `msgs.pkl`, `stats.json`, `embeddings.npz`, `df_*.json` 등)는 저장소에 올리지 않습니다.**
  `.gitignore` 로 막혀 있고, 필요하면 위 파이프라인으로 카톡 내보내기에서 다시 만들면 됩니다.
- 빌드 단계에서 전화번호·이메일·계좌/주소·긴 숫자열·URL 메시지는 발췌·임베딩·통계에서 제외했습니다.
  위키 발췌에는 욕설·성적 표현·정치/지역 민감어도 한 번 더 걸러 넣습니다.
- 사이트는 `<meta name="robots" content="noindex,nofollow,noarchive">` 와 `robots.txt` 로 검색 노출을 막았습니다.
  **링크를 아는 방 멤버만** 보는 용도예요.
- 사이트가 외부로 보내는 요청은 오늘의 리더보드(textdb.online 무료 공유 KV — 닉네임·시도 수·힌트 수·시각만) 하나뿐입니다.
  리더보드를 끄면 완전히 오프라인으로 동작합니다.
- 이 저장소는 방 멤버용 팬메이드입니다. 원문 대화의 권리는 방 멤버 각자에게 있고, 외부 재배포·검색 노출은 하지 않는 걸 전제로 합니다.

---

## 협업하는 법

- **위키 문서 추가/수정**: `tools/lolbung_content.py` 에 `E(...)` 를 추가하고 `python3 tools/lolbung_build.py` 로 다시 빌드.
  문장 안의 숫자는 `{{n:검색어}}`, `{{spk:화자}}` 같은 자리표시자로 쓰면 데이터에서 자동으로 채워집니다.
- **게임 출제 풀 조정**: 빼고 싶은 단어는 `tools/config/v2_block.txt`, 먼저 넣고 싶은 단어는 `TARGET_POOL` 에.
  `python3 tools/lolbung_poolgen.py` 로 500개를 미리 확인.
- **화면·게임 로직**: `tools/lolbung_template.html` (위키·맨틀 두 탭, 힌트·리더보드·유사도 순위 JS).
- **토큰화·임베딩**: `tools/lolbung_analyze.py` (`LOL_DIM`, `LOL_MINDF`, `config/preserve.txt`, `config/extra_vocab.txt`).
- **오늘의 정답 지정**: `lolbung_template.html` 의 `DAILY_OVERRIDES = {'YYYY-MM-DD': '단어'}`.
- 브랜치에서 작업 후 PR 을 올려 주세요. `main` 에 머지되면 GitHub Pages 로 그대로 배포됩니다.

## 참고

- 알고리즘: Shifted PPMI(α=0.75, shift=1) → Truncated SVD 96차원 → L2 정규화 → int8 양자화.
  유사도 = 코사인(내적) × 100, 소수 둘째 자리 표시. 자세한 수식과 파라미터는 `tools/README.md`.
- 사이트의 모든 데이터는 빌드 시점에 `index.html` 안에 JSON + base64(int8 임베딩)로 심깁니다.
- 문의는 저장소 이슈로 남겨 주세요.
