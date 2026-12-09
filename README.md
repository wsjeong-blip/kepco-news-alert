# 한전 뉴스 알림 (kepco-news-alert)

한국전력·한전 관련 기사와 개인정보·다크웹 기사를 지정한 언론사에서 찾고, 랜섬웨어 유출 사이트에 한전이나 국내 기관이 올라오면 텔레그램으로 알려주는 GitHub Actions 봇입니다.

## 동작 방식

- **실행 주기:** 5분마다 확인
  - GitHub 자동 실행은 실제로 1시간에 한 번 정도만 시작되는 경우가 많아, 자동 실행 한 번이 **5시간 30분 동안 5분마다 반복 확인**합니다. 그 사이 GitHub가 다음 실행을 예약해 두어, 앞 실행이 끝나면 바로 이어집니다.
  - 직접 실행(Run workflow)은 한 번만 확인하고 끝납니다.
- **판단 기준:** 기사 **제목**에 키워드가 있으면 알림을 보냅니다.
- **중복 방지:** 보낸 기사는 `seen.json`에 기록해 다시 보내지 않습니다. 언론사가 달라도 제목이 같으면 한 번만 보냅니다.
- **오래된 기사 제외:** 발행 후 6시간이 지난 기사는 보내지 않습니다.
- **같은 사건 묶기:** 이미 보낸 제목과 매우 비슷한 제목은 보내지 않습니다 (`SIMILAR_TITLE`).
- **알림 폭주 방지:** 한 번 실행에 개별 알림은 최대 5건이고, 나머지는 "📚 관련 기사 N건 더" 한 메시지로 묶어 보냅니다 (`MAX_PER_RUN`).
- **첫 실행:** `seen.json`이 없을 때는 기존 기사를 기록만 하고 알림은 보내지 않습니다.

## 알림 조건 (A + B 조합)

| 구분 | 단어 |
|---|---|
| A-핵심 | 한국전력공사, 한국전력, 한전, KEPCO/kepco, 켑코, Korea Electric Power, kepco.co.kr, 한전ON |
| A-보조 | SRM, 조달 (다른 기관에도 흔해서 조건이 더 엄격함) |
| B-강 (보안 사고) | 개인정보, 고객정보, 주민번호, 계좌번호, 다크웹, darkweb, 유출, 해킹, 해커, 침해, 랜섬웨어, 탈취, 털렸, 사이버, 악성코드, 피싱, 스미싱, 도용, 노출, 디도스, breach, leak, hack, ransomware, cyber 등 |
| B-약 (넓은 단어) | 정보, 피해, 보안, 공격 |

| 어디서 | 조건 | 알림 |
|---|---|---|
| 제목 | A-핵심 + B-강 | 🚨 한전+보안 |
| 제목 | A-핵심 + B-약 | ⚡ 한전+참고 |
| 제목 | A-보조 + B-강 | 🚨 한전+보안 |

- 기사 **제목만** 보고 판단합니다.
- A-보조(SRM, 조달)는 제목에서만, B-강과 함께 있을 때만 인정합니다.

### 계열사 제외

아래 계열사 이름은 A에서 제외합니다.

한전KPS, 한전KDN, 한국전력기술(한전기술), 한전원자력연료, 한전MCS, 한전산업개발, 한전ENS, 한전FMS, 한전CSC, 한전전력연구원, 한국전력거래소, 한국전력정보, KEPCO KPS/KDN/E&C/NF/ENS/MCS

## 다크웹 (랜섬웨어 유출 사이트) 감시

랜섬웨어 조직이 유출 사이트에 새 피해 기관을 올리면 ransomware.live가 이를 모아 공개합니다. 이 피드를 확인해 아래 경우 알림을 보냅니다.

| 조건 | 알림 표시 |
|---|---|
| 피해 기관명·설명에 KEPCO, Korea Electric Power, kepco.co.kr, 한국전력, 한전 포함 | 🚨 한전+보안 [다크웹] |
| 피해 기관 국가가 한국(KR) — 기본은 꺼짐 (`RANSOMWARE_COUNTRY = "KR"`로 켬) | ⚡ 한전+참고 [다크웹] |

감시 단어는 `RANSOMWARE_WATCH`, 국가 조건은 `RANSOMWARE_COUNTRY`에서 바꿀 수 있습니다 (`""`로 두면 국내 기관 알림 끔).

## 감시 언론사

| 분류 | 언론사 |
|---|---|
| 방송 | KBS, MBC, SBS, YTN, JTBC, MBN, 채널A, TV조선, 연합뉴스TV |
| 통신 | 연합뉴스, 뉴시스, 뉴스1 |
| 신문 | 조선일보, 중앙일보, 동아일보, 한겨레, 경향신문, 한국일보, 매일경제, 한국경제 |
| 보안 | 보안뉴스, 데일리시큐, 데이터넷 |
| 다크웹 | 랜섬웨어 유출 사이트 (ransomware.live), 해킹 포럼 유출 게시글 (Dark Web Informer) |
| 기타 | 위 목록 밖 모든 언론사 (네이버·구글에서 A+B 조합으로 잡힌 기사) |

## 기사 수집 경로

| 경로 | 대상 | 비고 |
|---|---|---|
| 언론사 RSS 직접 요청 | 보안뉴스, 데일리시큐 | 전체기사 피드를 받아 키워드로 거름 (가장 빠름) |
| 구글 뉴스 RSS | 모든 언론사 | A 단어 + B 단어로 검색 후 제목에서 A+B 조합만 남김 |
| ransomware.live RSS | 랜섬웨어 유출 사이트 | 다크웹에 직접 접속하지 않고 공개 집계 피드 사용 |
| Dark Web Informer RSS | 해킹 포럼 유출·판매 게시글 | 제목·요약에 KEPCO, Korea Electric Power, 한전 등이 있으면 🚨 [포럼 유출] |
| 네이버 뉴스 API (선택) | 모든 언론사 | A 단어로 최신 100건씩 검색 후 A+B 조합만 남김. NAVER API HUB 키 등록 시 사용 |

## 파일 구성

```
kepco_alert.py                      # 한전 기사 수집·필터·텔레그램 전송
leak_scrap.py                       # 개인정보 유출 기사 모음 (하루 5번 공유)
.github/workflows/kepco-alert.yml   # 한전 알림: 5분마다 실행
.github/workflows/leak-scrap.yml    # 유출 기사 모음: cron-job.org 정시 실행 / 수동 실행
seen.json                           # 한전 알림 기록 (자동 생성·갱신, 직접 수정 X)
leak_seen.json                      # 유출 기사 모음 기록 (자동 생성·갱신, 직접 수정 X)
README.md                           # 이 문서
```

두 기능은 서로 독립적으로 돕니다 (실행 방식·기록 파일·텔레그램 봇·방이 모두 따로).

외부 라이브러리를 쓰지 않으므로 `requirements.txt`는 필요 없습니다.

## 설정 (Settings → Secrets and variables → Actions)

| 이름 | 필수 | 내용 |
|---|---|---|
| `TELEGRAM_BOT_TOKEN` | 필수 | BotFather에서 받은 봇 토큰 |
| `TELEGRAM_CHAT_ID` | 필수 | 한전 알림방 채팅 ID (`-100`으로 시작하는 음수) |
| `TELEGRAM_LEAK_BOT_TOKEN` | 필수 | 유출 기사 모음용 봇 토큰 (pipc_alert_bot) |
| `TELEGRAM_LEAK_CHAT_ID` | 필수 | 유출 기사 모음방 채팅 ID |
| `NAVER_CLIENT_ID` | 선택 | NAVER API HUB Client ID |
| `NAVER_CLIENT_SECRET` | 선택 | NAVER API HUB Client Secret |

추가 설정:
- Settings → Actions → General → Workflow permissions → **Read and write permissions** (`seen.json`·`leak_seen.json` 저장용)
- 저장소는 **Public** 권장 (비공개는 무료 실행 시간 월 2,000분 초과)

## 텔레그램 연결 테스트

Actions → KEPCO news alert → **Run workflow**에서 **텔레그램 테스트 메시지 보내기**를 체크하고 실행하면 3단계 진단(① 토큰 ② 알림방 ③ 메시지 전송)을 하고 알림방에 ✅ 테스트 메시지를 보냅니다. 결과는 Summary 맨 위 **텔레그램 진단**에 표시됩니다. 뉴스 확인은 평소대로 함께 실행됩니다.

## 실행 결과 확인

Actions 탭에서 실행을 누르면 **Summary**에 표가 나옵니다.

1. **요청 결과 (출처별):** RSS·구글·네이버 요청의 성공/실패/건너뜀과 실패 사유
2. **언론사별 결과:** 언론사마다 수집 / 키워드 일치 / 신규 / 전송 건수와 수집 경로
3. **신규 기사:** 이번 실행에서 새로 잡힌 기사 목록

## 자주 바꾸는 설정 (`kepco_alert.py` 상단)

| 바꿀 것 | 수정할 곳 |
|---|---|
| A 단어 | `A_KEYWORDS` |
| B 단어 | `B_STRONG` / `B_BROAD` |
| 네이버·구글 검색어 | `SEARCH_A` |
| 제외할 계열사 | `AFFILIATES` |
| 감시 언론사 | `OUTLETS` (`"도메인": ("표시명", "분류")` 형식으로 한 줄 추가/삭제) |
| 직접 RSS 피드 | `DIRECT_FEEDS` |
| 다크웹 감시 단어 / 국가 | `RANSOMWARE_WATCH` / `RANSOMWARE_COUNTRY` |
| 오래된 기사 기준 | `MAX_AGE` (기본 6시간) |
| 실행 주기 | `kepco-alert.yml`의 `cron` (최소 5분) |

## 문제 해결

| 증상 | 확인할 것 |
|---|---|
| 실행은 성공인데 알림이 없음 | Summary의 신규 건수 확인. 0이면 새 기사가 없는 것 (정상) |
| 같은 기사가 반복해서 옴 | Workflow permissions가 Read and write인지 확인 |
| 텔레그램 전송 오류 | 토큰·채팅 ID 확인, 봇이 알림방에 들어가 있는지 확인 |
| 특정 출처가 계속 실패 | Summary 표 1의 비고(실패 사유) 확인 |
| 자동 실행이 멈춤 | Actions 탭에서 워크플로가 비활성화되지 않았는지 확인 |

---

# 개인정보 유출 기사 모음 (`leak_scrap.py`)

한전과 상관없이 **개인정보 유출·해킹 기사 전체**를 모아, 하루 3번(08:30·14:00·18:00) 별도 텔레그램 방에 목록으로 공유합니다.

## 동작 방식

- **공유 시각:** 08:30 · 14:00 · 18:00 (KST), 하루 3번
  - **정시 실행:** cron-job.org(무료 외부 예약 서비스)가 공유 시각에 GitHub API로 `leak-scrap.yml`을 실행합니다. GitHub 자체 예약 실행은 늦거나 빠지는 일이 많아 쓰지 않습니다. 설정 방법은 아래 **정시 실행 설정**을 보세요.
  - **중복 공유 없음:** 공유 시각마다 1번만 보냅니다. 같은 시각에 두 번 실행돼도 이미 보냈으면 메시지 없이 조용히 끝납니다.
  - 정시 실행이 실패하면 그 시각은 건너뛰고, 다음 공유 때 그동안의 기사를 함께 보냅니다.
  - 항상 **직전 공유 이후** 나온 기사를 모으므로, 늦어져도 기사를 놓치지 않습니다 (18:00 → 다음 날 08:30 사이 기사도 08:30에 포함).
  - **Actions → Leak news digest → Run workflow**로 언제든 지금 바로 공유할 수 있습니다.
- **수집:** 보안뉴스·데일리시큐 RSS, 구글 뉴스, 네이버 뉴스 API(키 있을 때) — 한전 알림과 같은 수집 함수 사용
- **유출 기사 판단 (제목 기준):** 개인정보·고객정보·주민번호·카드번호 등 + 유출·해킹·털렸다·탈취 등이 함께 있거나, "73만건 유출"처럼 건수와 유출이 함께 있으면 포함. 이미 공유한 사건 이름 + 해킹·유출 단어가 있는 후속 기사도 포함. 기술유출·자금유출·보안 제품 홍보 기사는 제외 ([사설]·[칼럼]·[이주의 책] 등은 참고용으로 포함, 빼려면 `EXCLUDE_OPINION = True`)
- **전체 출처가 실패하면** 공유하지 않고 기록도 남기지 않습니다 → 다음 실행 때 다시 시도
- **텔레그램 전송이 실패하면** 기록하지 않습니다 → 다음 실행 때 다시 시도

## 중복 거르기 (3단계)

| 단계 | 거르는 것 | 방법 |
|---|---|---|
| 1. 같은 기사 | 같은 기사가 검색어마다 겹치거나 주소가 조금 다른 경우 | 주소 정규화(`utm_`, `ref` 등 제거, `m.`/`www.` 통일) + 제목 정규화 |
| 2. 같은 사건 | 언론사만 다르고 같은 사건인 기사 (예: "카드사도 해킹 못 피했다…현대카드" / "퍼져가는 해킹 사고…현대카드서") | 이번에 모은 기사 제목들에 **여러 번 반복되는 기관명**(현대카드, NHN페이코 …)을 사건 이름으로 보고 한 사건으로 묶어 **대표 1건 + 외 N건**으로 표시. 조사가 붙거나(현대카드서) 앞에 다른 말이 붙어도(한국예탁결제원) 같은 이름으로 봄. 별칭은 `ALIASES`로 통일 (한국전력공사·한국전력·KEPCO → 한전) |
| 3. 이미 공유한 사건 | 이전 공유 때 보낸 사건의 반복 기사 | 7일간 기억. 같은 내용 반복이면 숨기고, **처음 나온 후속 단어**(조사·착수·과징금·소송·보상·해커·텔레그램 등)가 있으면 "🔁 후속 보도"로 1줄만 표시 |

- 대표 기사는 **주요 언론사(통신 → 방송 → 신문 → 보안지) → 원문 주소 → 먼저 나온 기사** 순으로 고릅니다.
- 기관명이 여러 개인 제목("현대카드·NHN페이코 정보관리 구멍")은 더 많이 보도된 쪽 사건으로 들어갑니다.

## 메시지 예시

```
🛡 개인정보 유출 기사 12/08 11:09
12/08 09:07 이후 · 새 사건 1건 · 후속 1건

1. [속보] 우체국서 국민 이름·전화번호·주소 등 73만건 유출 (뉴스1, 외 4건)
https://www.news1.kr/...

🔁 후속 보도 (이미 공유한 사건의 새 소식)

1. 개보위, 한전 152만명 개인정보 유출 조사 착수 (뉴시스, 외 12건)
https://www.newsis.com/...
```

## 자주 바꾸는 설정 (`leak_scrap.py` 상단)

| 바꿀 것 | 수정할 곳 |
|---|---|
| 공유 시각 | `SLOTS` (KST, "시:분") + cron-job.org 예약 시각 같이 수정 |
| 검색어 | `NAVER_QUERIES` / `GOOGLE_QUERIES` |
| 유출 판단 단어 / 제외 단어 | `PII`, `INCIDENT` / `EXCLUDE`, `NOISE` |
| 같은 기관 다른 이름 | `ALIASES` (예: `"SKT": "SK텔레콤"`, `"우본": "우체국"`) |
| 기관명으로 오인되는 흔한 단어 | `GENERIC`(이 글자로 시작하면 제외) / `GENERIC_EXACT`(그 단어 자체일 때만 제외) |
| 후속 보도로 볼 단어 | `FOLLOW_WORDS` |
| 후속 보도 끄기 (같은 사건은 무조건 1번만) | `SHOW_FOLLOWUP = False` |
| 새 기사 없을 때 "없음" 메시지 끄기 | `SEND_EMPTY = False` |
| 사건 기억 기간 | `KEEP_DAYS` (기본 7일) |

## 문제 해결

| 증상 | 확인할 것 |
|---|---|
| 공유가 안 옴 | cron-job.org 실행 기록에서 응답 코드 확인. 401/403이면 GitHub 토큰 만료·권한 문제 → 토큰 재발급. 204인데 안 오면 Actions → Leak news digest 실행이 실패(빨간색)했는지 확인. 급하면 Leak news digest → Run workflow |
| 같은 사건이 따로 나옴 | 기관명을 다르게 부른 경우 → `ALIASES`에 추가 |
| 다른 사건이 묶임 | 기관명으로 오인된 흔한 단어 → `GENERIC` 또는 `GENERIC_EXACT`에 추가 |
| 후속 보도가 너무 많음 | `FOLLOW_WORDS`에서 단어 빼기, 또는 `SHOW_FOLLOWUP = False` |

## 정시 실행 설정 (cron-job.org)

GitHub 자체 예약 실행은 수십 분~몇 시간씩 늦거나 빠지는 일이 많아서, 무료 외부 예약 서비스 cron-job.org가 정해진 시각에 GitHub에 "지금 실행해"라고 요청하게 합니다. 처음 한 번만 설정하면 됩니다.

### 1) GitHub 토큰 만들기 (실행 요청 권한만 있는 토큰)

1. GitHub 오른쪽 위 프로필 → **Settings → Developer settings → Personal access tokens → Fine-grained tokens → Generate new token**
2. **Token name**: `leak-scrap-trigger` / **Expiration**: 최대한 길게 (만료되면 다시 만들어야 함)
3. **Repository access**: **Only select repositories** → `kepco-news-alert`
4. **Permissions → Repository permissions → Actions: Read and write** (다른 권한은 주지 않음)
5. **Generate token** → 표시된 토큰 복사 (이 화면을 벗어나면 다시 볼 수 없음)

### 2) cron-job.org 작업 만들기 (2개)

cron-job.org 가입 후 **Create cronjob**. 두 작업 모두 아래 내용은 같고, 시각만 다릅니다.

| 항목 | 값 |
|---|---|
| URL | `https://api.github.com/repos/wsjeong-blip/kepco-news-alert/actions/workflows/leak-scrap.yml/dispatches` |
| 요청 방식 (ADVANCED 탭 → Request method) | `POST` |
| Headers | `Accept: application/vnd.github+json`<br>`Authorization: Bearer (1번에서 만든 토큰)`<br>`X-GitHub-Api-Version: 2022-11-28`<br>`Content-Type: application/json` |
| Request body | `{"ref":"main","inputs":{"force":"false"}}` |
| Time zone | `Asia/Seoul` |

| 작업 | 실행 시각 (Custom) |
|---|---|
| 오전 공유 | 매일 **8시 30분** |
| 오후 공유 | 매일 **14시, 18시 / 0분** |

- `"force":"false"`가 중요합니다. 공유 시각이 아닐 때 잘못 실행돼도 보내지 않고, 이미 보낸 시각이면 다시 보내지 않습니다.
- 저장 후 **TEST RUN**을 누르면 응답 코드 **204**(또는 200)가 나와야 정상입니다. 이때는 공유 시각이 아니라서 텔레그램 메시지는 오지 않고, Actions에 Leak news digest 실행이 하나 생기면 연결된 것입니다.
- 실패 알림(Notify on failure)을 켜 두면 토큰이 만료됐을 때 메일로 알려줍니다.
