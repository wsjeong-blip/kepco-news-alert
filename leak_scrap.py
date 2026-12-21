"""개인정보 유출 기사 모음 → 텔레그램 (하루 5번 정리해서 공유)
- 공유 시각: 08:00·17:00 (KST). 직전 공유 이후 새로 나온 유출 기사만 대상
- 정시 실행: cron-job.org가 공유 시각에 leak-scrap.yml을 실행 (GitHub 자체 예약 실행은 쓰지 않음)
- 같은 사건(언론사만 다르고 내용이 같은 기사)은 대표 1건 + "외 N건"으로 묶음
- 이미 공유한 사건의 기사는 숨기고, 새 내용이 있으면 "🔁 후속 보도"로 1줄만 표시
- 수집 함수·언론사 목록은 kepco_alert.py 것을 그대로 사용

환경변수
  TELEGRAM_BOT_TOKEN, TELEGRAM_LEAK_CHAT_ID  (필수: 워크플로에서 pipc_alert_bot 토큰을 넣어줌)
  NAVER_CLIENT_ID, NAVER_CLIENT_SECRET       (선택: 없으면 네이버는 건너뜀)
  FORCE_SEND=true                            (선택: 공유 시각과 상관없이 지금 바로 공유)
  LEAK_MIN_DELAY=10                          (선택: 공유 시각 + N분이 지나야 보냄. 예비 실행을 붙일 때 사용)
"""
import html
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone

from kepco_alert import (DIRECT_FEEDS, KST, OUTLETS, clean, host_name, http_get,
                         outlet_of, parse_date)

STATE_FILE = "leak_seen.json"

# ── 자주 바꾸는 설정 ──
SLOTS = ["08:00", "17:00"]  # 공유 시각 (KST, "시:분")
KEEP_DAYS = 7                        # 공유한 사건을 기억하는 기간 (후속 보도 판단용)
KEEP_TITLE_DAYS = 90                 # 공유한 기사 제목을 기억하는 기간 (오래된 기사가 다시 올라와도 거름)
KEEP_URL_DAYS = 30                   # 공유한 기사 주소를 기억하는 기간
MAX_URL_AGE_DAYS = 3                 # 기사 주소에 들어 있는 날짜가 이보다 오래되면 제외 (예: /2026/10/24/)
FIRST_LOOKBACK = timedelta(hours=12)  # 첫 실행 때 거슬러 올라갈 시간
MAX_LOOKBACK = timedelta(hours=24)   # 아무리 오래 쉬었어도 이 이상은 안 거슬러 올라감
SIMILAR_TITLE = 0.5                  # 제목 글자쌍 유사도 (0~1, 높을수록 엄격)
SHOW_FOLLOWUP = True                 # False면 이미 공유한 사건은 완전히 숨김
SEND_EMPTY = True                    # 새 기사가 없어도 "없음" 메시지를 보낼지
EXCLUDE_OPINION = False              # True면 [사설]·[칼럼]·[기고]·[이주의 책] 등 의견·소개 기사 제외

# 검색어
NAVER_QUERIES = ["개인정보 유출", "고객정보 유출", "회원정보 유출", "해킹 정보 유출", "랜섬웨어 해킹"]
GOOGLE_QUERIES = ["(개인정보 OR 고객정보 OR 회원정보) (유출 OR 해킹 OR 털렸다)",
                  '"정보 유출" 해킹', "랜섬웨어 (유출 OR 감염)"]

# ── 유출 기사 판단 (제목 기준) ──
PII = ["개인정보", "개인 정보", "고객정보", "고객 정보", "회원정보", "회원 정보", "이용자 정보",
       "이용자정보", "주민번호", "주민등록번호", "카드번호", "카드정보", "카드 정보", "계좌번호",
       "신상정보", "정보유출", "정보 유출"]
STRICT_PII = ["개인", "고객", "회원", "이용자", "주민", "카드번호", "계좌번호", "신상"]
INCIDENT = ["유출", "해킹", "털렸", "털려", "털린", "탈취", "노출", "랜섬웨어", "침해", "다크웹",
            "샜", "새나가", "새어나", "뚫렸", "뚫려"]
HACK = ["해킹", "랜섬웨어", "사이버 공격", "사이버공격", "침해사고"]
HACK_DAMAGE = ["유출", "털", "탈취", "피해", "감염", "사고", "당해", "공격받", "뚫"]
EXCLUDE = ["기술유출", "기술 유출", "기술 정보", "영업비밀", "설계도", "인재유출", "인재 유출", "두뇌유출", "자금", "현금", "순유출",
           "오염수", "기름", "원유", "가스", "누출", "예금", "외화", "폐수"]
NOISE = ["출시", "세미나", "공모전", "인증 획득", "인증획득", "협약", "MOU", "캠페인", "솔루션",
         "컨퍼런스", "조달 등록", "조달등록", "체결"]

# ── 후속 보도 판단용 ──
# 이미 공유한 사건이라도, 제목에 아래 단어 중 그 사건에서 처음 나온 단어가 있으면 "새 소식"으로 봄
# (예: 처음엔 '유출'만 → 다음엔 '조사 착수' → 그다음 '과징금'이 나올 때마다 1줄씩)
FOLLOW_WORDS = """조사 착수 수사 경찰 검찰 고발 고소 압수수색 검거 체포 구속 기소 과징금 과태료 처분 제재 소송 집단
배상 보상 보험 사과 청문회 국감 국정감사 징계 문책 사퇴 사임 경질 승진 해커 협박 판매 거래 매물 다크웹
텔레그램 추가 늘어 확대 증가 2차 피해사례 대책 점검 감사 원인 경로 재발 SEC 주가 하락 급락""".split()

# ── 같은 사건 판단용 ──
# 같은 기관을 다르게 부르는 이름 → 하나로 통일 (필요하면 추가)
ALIASES = {"한국전력공사": "한전", "한국전력": "한전", "KEPCO": "한전", "켑코": "한전",
           "개인정보보호위원회": "개보위", "개인정보위": "개보위", "우정사업본부": "우체국",
           "예탁원": "예탁결제원", "KSD": "예탁결제원",
           "한국수력원자력": "한수원", "한국산업인력공단": "산업인력공단", "한국인터넷진흥원": "KISA",
           "인터넷진흥원": "KISA", "국민건강보험공단": "건보공단", "건강보험공단": "건보공단",
           "한국토지주택공사": "LH", "국민연금공단": "국민연금"}
# 기관명이 아닌 흔한 단어 (이 단어로 시작하는 토큰은 기관명으로 보지 않음)
# (1) 이 글자로 '시작'하는 단어는 기관명이 아님 (개인정보도, 고객정보, 털렸다, 뚫렸다, 2차피해 …)
GENERIC = """개인 정보 고객 회원 이용자 주민 계좌 카드 번호 유출 해킹 해커 털 뚫 샜 새나 새어 탈취 노출
랜섬 다크웹 텔레그램 pg 밴사 침해 사이버 보안 피해 2차 사고 조사 착수 단독 속보 종합 포토 특징주 이슈 심층 기획
확인 우려 대책 보상 보험 사과 대국민 또 이번 결국 잇단 잇따 줄줄 연이 이어 명의 도용 스미싱 피싱 보이스
경찰 수사 과징금 소송 집단 청문 국회 의원 직원 포함 까지 가능 논란 의혹 협상 판매 거래 매물 건당 현장
점검 총력 선제 방지 예방 강화 체계 관리 실태 전면 개편 올해 최대 역대 사상 수십 수백 수천 사실 전격 긴급
비상 불안 확산 파문 파장 후폭풍 여파 하락 급락 주가 증시 대응 신고 통지 안내 주의 당부 의뢰 처분 제재 부과
검토 추진 마련 가동 시행 지원 제공 무상 무료 차단 방어 조치 발생 정황 주장 의심 추정 등장 게시 공개 확보
사칭 악성 메일 문자 공격 감염 자료 금융사기 이용권 약 여건 여명 만명 만건 명분 뉴스 기자 사설 칼럼 데스크
만평 오늘 어제 내일 지난 이달 지난달 한달 두달 닷새 사흘 이틀 암호화 평문 상태 항목 내용 경위 원인 경로
책임 통감 올라온 올라와 있어 있다 없다 없는 허위 가짜 유도 여러 디지털 플랫폼 기승 이름 전화번호 주소
연락처 이메일 필요 예약 구멍 주주 일부 여부 파악 판박이 일상 안전 위험 비밀 우회 허점 취약 패치 업데이트
토큰 구제 주문 결제 추가 하루 덮친 탈퇴 위협 복구 노린 연쇄 초비상 매출 악재 대목 연말 급증 도미노
운영사 수탁사 위탁사 법정 보름 폭증 협의체 사각지대 타임라인 무색 생년월일 제어망 조달망 비상대응 대응본부
검사 공포 넘어 논의 동네 막아 진료 휴진 도구 기말 성적 대상 부각 리스크 징벌 전방위 대한민국
과부하 고삐 영업망 날벼락 빠져 당했 당하 이어 잇달 줄이 커진 커지 뒤집 예고 조준 빨간불 돌발 몰랐 늦장 늑장
개발 학생 교사 환자 시민 소비자 가입자 투자자 가맹 소상공인 이용 사용자 임직원 퇴직 협력 납품 거래처
받아 받았 당했 당해 드러 밝혀 알려 알고 몰라 못 안 곳 모두 전체 대규모 대량 무더기 대거 수법 방식 정부""".split()

# (2) 이 단어 '그 자체'일 때만 기관명이 아님 (조사만 붙은 형태 포함)
#     → '한국예탁결제원', '국민은행', '기업은행', '금융결제원', '서울대병원'은 기관명으로 인정
GENERIC_EXACT = set("""한국 국내 전국 국가 국민 금융 신용 기업 공기업 공공 기관 공공기관 은행 대학 학교 병원 서울
미국 중국 북한 일본 대만 호주 영국 독일 프랑스 인도 캐나다 베트남 해외 글로벌 세계 산업 업계 산업계 유통 유통업계 제조업 의료기관 금융권 금융계 금융기관
증권가 카드사 카드업계 당국 금감원 금융당국 금융위 과기정통부 경찰청 서울경찰청 서비스 시스템 서버 데이터
사이트 홈페이지 앱 계정 페이지 웹 인증 로그인 비밀번호 대표 사장 회장 장관 위원장 청장 내부 외부 민감
협력사 고객사 자회사 계열사 ai 회사 기관들 기업들 증권 증권사 보험 보험사 카드 저축은행 페이 대기업 중소기업 투자회사 클라우드 플랫폼 쇼핑몰""".split())

GENERIC_PREFIX = tuple(GENERIC)


def _re(words):
    return re.compile("|".join(sorted(map(re.escape, words), key=len, reverse=True)), re.IGNORECASE)


PII_RE, STRICT_RE, INC_RE = _re(PII), _re(STRICT_PII), _re(INCIDENT)
HACK_RE, DMG_RE, EXCL_RE, NOISE_RE = _re(HACK), _re(HACK_DAMAGE), _re(EXCLUDE), _re(NOISE)
ALIAS_RE = _re(ALIASES)


# 사건 보도가 아닌 의견·칼럼·책 소개 등 (제목 앞 [ ] 말머리로 판단)
OPINION_RE = re.compile(r"^\s*[\[【(]\s*(사설|칼럼|기고|시론|오피니언|기자수첩|데스크|만평|이주의 책|신간|책|"
                        r"간추린|사진|포토|카드뉴스|광고)")
# 커뮤니티·블로그 글 (구글 뉴스가 뉴스처럼 섞어 보내는 경우)
# 제목이 사진·영상 파일 이름으로 끝나는 글 (예: '신개념 개인정보유출.jpg')
COMMUNITY_TITLE_RE = re.compile(r"\.(jpg|jpeg|gif|png|webp|mp4|avi)\s*$", re.IGNORECASE)
COMMUNITY_DOMAINS = (
    "ruliweb.com", "dcinside.com", "theqoo.net", "fmkorea.com", "clien.net", "ppomppu.co.kr",
    "bobaedream.co.kr", "mlbpark.donga.com", "instiz.net", "82cook.com", "todayhumor.co.kr",
    "humoruniv.com", "inven.co.kr/board", "pann.nate.com", "damoang.net", "supple.kr", "etoland.co.kr",
    "slrclub.com", "ygosu.com", "dogdrip.net", "natepann.com", "arca.live", "quasarzone.com",
    "cafe.naver.com", "cafe.daum.net", "blog.naver.com", "tistory.com", "brunch.co.kr", "velog.io",
    "reddit.com", "x.com", "twitter.com", "facebook.com", "instagram.com", "youtube.com",
    "linkedin.com", "medium.com")
COMMUNITY_NAMES = ("루리웹", "디시인사이드", "더쿠", "에펨코리아", "클리앙", "뽐뿌", "보배드림", "엠엘비파크",
                   "인스티즈", "82쿡", "오늘의유머", "웃긴대학", "네이트판", "다모앙", "인벤 커뮤니티",
                   "아카라이브", "퀘이사존", "네이버 블로그", "네이버 카페", "다음 카페", "티스토리", "브런치")


def is_community(it):
    """커뮤니티 글이면 True: 제목이 .jpg/.gif 등 파일 이름으로 끝나거나, 커뮤니티·블로그 주소/이름"""
    if COMMUNITY_TITLE_RE.search(it["title"]):
        return True
    where = " ".join([it.get("link", ""), it.get("srcurl", "")]).lower()
    if any(d in where for d in COMMUNITY_DOMAINS):
        return True
    return any(n in (it.get("src") or "") for n in COMMUNITY_NAMES)


# 기사 주소 속 날짜: /2026/10/24/, 2026-10-24, 20261024 …
URL_DATE_RE = re.compile(r"(?<!\d)(20\d{2})([/\-_.]?)(0[1-9]|1[0-2])\2(0[1-9]|[12]\d|3[01])")


def url_date(url):
    """기사 주소에 들어 있는 날짜 (없거나 이상하면 None). 구글 뉴스 주소는 원문이 감춰져 있어 확인 불가"""
    if not url or "news.google.com" in url:
        return None
    for y, _, m, d in URL_DATE_RE.findall(url):
        try:
            return datetime(int(y), int(m), int(d), tzinfo=KST)
        except ValueError:
            continue
    return None


LEAK_VERB_RE = re.compile(r"유출|털렸|털려|털린|탈취|샜|새나가|새어나")
COUNT_RE = re.compile(r"\d[\d,.]*\s*(만|천|억)?\s*(여)?\s*(건|명)")


def is_leak(title):
    """제목만 보고 개인정보 유출·해킹 기사인지 판단"""
    if EXCLUDE_OPINION and OPINION_RE.search(title):
        return False
    strict = STRICT_RE.search(title)
    if EXCL_RE.search(title) and not strict:   # 기술유출·자금유출·기름유출 등
        return False
    if PII_RE.search(title) and INC_RE.search(title):
        return True
    if LEAK_VERB_RE.search(title) and ("정보" in title or COUNT_RE.search(title)):
        return True                            # "유출 정보", "73만건 유출" 등
    if HACK_RE.search(title) and DMG_RE.search(title):
        return not (NOISE_RE.search(title) and not strict)   # 보안 제품 홍보성 기사 제외
    return False


# ── 정규화 / 유사도 ──
DROP_PARAMS = {"utm_source", "utm_medium", "utm_campaign", "utm_content", "utm_term", "ref",
               "from", "fbclid", "wlog_tag3", "did", "influxdiv", "plink", "cooper",
               "division", "input"}


def norm_url(u):
    s = urllib.parse.urlsplit((u or "").strip())
    host = s.netloc.lower()
    for pre in ("www.", "m."):
        if host.startswith(pre):
            host = host[len(pre):]
    q = urllib.parse.urlencode([(k, v) for k, v in urllib.parse.parse_qsl(s.query)
                                if k.lower() not in DROP_PARAMS])
    return urllib.parse.urlunsplit(("https", host, s.path.rstrip("/"), q, ""))


ALIAS_LOWER = {k.lower(): v for k, v in ALIASES.items()}


def alias(title):
    return ALIAS_RE.sub(lambda m: ALIAS_LOWER[m.group(0).lower()], title)


def strip_tags(title):
    return re.sub(r"\[.*?\]|【.*?】|\(.*?\)|<.*?>", " ", title)


def norm_title(title):
    return re.sub(r"[\W_]+", "", strip_tags(alias(title))).lower()


def bigrams(t):
    return {t[i:i + 2] for i in range(len(t) - 1)}


def similar(a, b):
    """a, b: bigram 집합"""
    return bool(a and b) and len(a & b) / len(a | b) >= SIMILAR_TITLE


def strip_heads(title):
    """[단독]·[속보] 같은 말머리만 지움 (괄호 안 내용은 남김: '숲(SOOP)'의 SOOP이 회사명)"""
    return re.sub(r"\[.*?\]|【.*?】|<.*?>", " ", title)


def org_tokens(title, top=None):
    """제목에서 기관·회사 이름 후보 단어를 순서대로 추림 (흔한 단어·숫자 제외)"""
    out = []
    for w in re.split(r"[^0-9A-Za-z가-힣]+", strip_heads(alias(title))):
        w = w.lower()
        if (len(w) < 2 or w[0].isdigit() or w.startswith(GENERIC_PREFIX) or w in out
                or w in GENERIC_EXACT or _bare(w) in GENERIC_EXACT):
            continue
        out.append(w)
    return out[:top]


PARTICLES = ("에서도", "에서", "까지", "마저", "조차", "으로", "도", "서", "은", "는", "이", "가", "의",
             "에", "와", "과", "를", "을", "로", "엔")


def _bare(w):
    """끝에 붙은 조사 하나 떼기: '예탁결제원도'→'예탁결제원', '현대카드서'→'현대카드' (남는 글자가 2자 이상일 때만)"""
    for p in PARTICLES:
        if w.endswith(p) and len(w) - len(p) >= 2:
            return w[: -len(p)]
    return w


def same_name(x, y):
    """'한전'↔'한전서', '현대카드'↔'현대카드서', '예탁결제원도'↔'한국예탁결제원'을 같은 이름으로 봄"""
    for a in {x, _bare(x)}:
        for b in {y, _bare(y)}:
            s, l = (a, b) if len(a) <= len(b) else (b, a)
            if (len(s) >= 2 and l.startswith(s)) or (len(s) >= 3 and s in l):
                return True
    return False


# ── 수집 ──
SOURCE_LOG = []


def log_source(name, ok, n=0, note=""):
    SOURCE_LOG.append((name, "성공" if ok else "실패", n, note))
    print(f"{name}: {'성공' if ok else '실패'} {n}건 {note}", flush=True)


def item(title, link, dom, date, via, src_name=None, srcurl=""):
    return {"title": title, "link": link, "url": norm_url(link), "outlet": dom, "date": date,
            "via": via, "src": src_name or OUTLETS.get(dom, ("기타 언론",))[0], "srcurl": srcurl}


def fetch_direct():
    items = []
    for dom, url in DIRECT_FEEDS.items():
        name = f"RSS {OUTLETS[dom][0]}"
        try:
            got = [item(clean(it.findtext("title")), (it.findtext("link") or "").strip(), dom,
                        parse_date(it.findtext("pubDate")), "RSS")
                   for it in ET.fromstring(http_get(url)).iter("item")]
            items += got
            log_source(name, True, len(got))
        except Exception as e:
            log_source(name, False, 0, str(e)[:120])
    return items


def fetch_naver():
    cid = (os.getenv("NAVER_CLIENT_ID") or "").strip()
    secret = (os.getenv("NAVER_CLIENT_SECRET") or "").strip()
    if not (cid and secret):
        SOURCE_LOG.append(("네이버 API", "건너뜀", 0, "키 미등록"))
        return []
    items = []
    for kw in NAVER_QUERIES:
        name = f"네이버 '{kw}'"
        try:
            url = ("https://naverapihub.apigw.ntruss.com/search/v1/news"
                   "?display=100&sort=date&format=json&query=" + urllib.parse.quote(kw))
            data = json.loads(http_get(url, {"X-NCP-APIGW-API-KEY-ID": cid,
                                             "X-NCP-APIGW-API-KEY": secret}))
            raw = data.get("items", [])
            for it in raw:
                orig = it.get("originallink") or it.get("link") or ""
                dom = outlet_of(orig) or "_other"
                sname = OUTLETS[dom][0] if dom != "_other" else host_name(orig)
                items.append(item(clean(it.get("title")), orig, dom,
                                  parse_date(it.get("pubDate")), "네이버", sname))
            log_source(name, True, len(raw))
        except Exception as e:
            log_source(name, False, 0, str(e)[:120])
    return items


def fetch_google():
    items = []
    for kw in GOOGLE_QUERIES:
        name = f"구글 '{kw[:20]}'"
        try:
            q = urllib.parse.quote(f"{kw} when:1d")
            url = f"https://news.google.com/rss/search?q={q}&hl=ko&gl=KR&ceid=KR:ko"
            raw = list(ET.fromstring(http_get(url)).iter("item"))
            for it in raw:
                src = it.find("source")
                srcurl = (src.get("url") or "") if src is not None else ""
                dom = outlet_of(srcurl) or "_other"
                title = clean(it.findtext("title"))
                sname = clean(src.text) if src is not None else ""
                if sname and title.endswith(" - " + sname):
                    title = title[: -len(sname) - 3]
                items.append(item(title, (it.findtext("link") or "").strip(), dom,
                                  parse_date(it.findtext("pubDate")), "구글", sname or None, srcurl))
            log_source(name, True, len(raw))
        except Exception as e:
            log_source(name, False, 0, str(e)[:120])
    return items


# ── 묶기 ──
CAT_RANK = {"통신": 0, "방송": 1, "신문": 2, "보안": 3, "기타": 4, "다크웹": 5}


def rep_key(it, far_future):
    """대표 기사 고르는 순서: 주요 언론사 → 원문 주소(구글 경유 아님) → 먼저 나온 기사"""
    cat = OUTLETS.get(it["outlet"], ("", "기타"))[1]
    return (CAT_RANK.get(cat, 4), "news.google.com" in it["link"], it["date"] or far_future)


# 두 이름이 함께 나온 제목 수가, 덜 나온 쪽 이름이 나온 제목 수의 이 비율 이상이면 같은 사건으로 합침
# (예: 'NCS'가 나온 제목 대부분에 '산업인력공단'도 있음 → 같은 사건 / '현대카드·NHN페이코' 비교 기사 몇 건은 합치지 않음)
COOCCUR_RATIO = 0.5
COOCCUR_MIN = 2


def pick_entities(items, known):
    """기사마다 '사건 이름'을 하나 고름
    - 이번에 모은 기사 제목들에 **여러 번 나오는 기관명**이 사건 이름 (현대카드, NHN페이코, 예탁결제원 …)
      → '로그인 없는 페이지서 뚫렸다…현대카드'처럼 앞에 다른 단어가 와도 현대카드로 잡힘
    - 이미 공유한 사건의 이름(known)은 한 번만 나와도 인정 → 후속 기사도 같은 사건으로 잡힘
    - 후보가 여럿이면: 이미 공유한 사건 이름 → 더 자주 나온 이름 → 제목 앞쪽 이름 순
    - **같은 제목에 자주 함께 나오는 이름은 하나로 합침**: 산업인력공단 · NCS · 직무능력은행 → 산업인력공단,
      한수원 · 원전 → 한수원 (합친 이름들은 it["names"]에 남겨 둠)"""
    toks = [org_tokens(it["title"]) for it in items]
    vocab = {t for ts in toks for t in ts}
    has = {t: {i for i, ts in enumerate(toks) if any(same_name(t, u) for u in ts)} for t in vocab}
    df = {t: len(has[t]) for t in vocab}
    is_known = {t: any(same_name(t, k) for k in known) for t in vocab}
    for t in vocab:
        if is_known[t]:
            df[t] = max(df[t], 2)

    # 이름 묶기 (union-find): 표기만 다른 이름 + 함께 자주 나오는 이름
    ents = sorted((t for t in vocab if df[t] >= 2), key=lambda t: (-is_known[t], -df[t], t))
    parent = {t: t for t in ents}

    def root(t):
        while parent[t] != t:
            parent[t] = parent[parent[t]]
            t = parent[t]
        return t

    def union(a, b):
        ra, rb = root(a), root(b)
        if ra != rb:   # 이미 공유한 이름 → 더 많이 나온 이름이 대표가 되도록
            keep, drop = sorted([ra, rb], key=lambda t: (-is_known[t], -df[t], t))
            parent[drop] = keep

    for i, a in enumerate(ents):
        for b in ents[i + 1:]:
            if same_name(a, b):
                union(a, b)
                continue
            co = len(has[a] & has[b])
            if co >= COOCCUR_MIN and co / min(len(has[a]), len(has[b])) >= COOCCUR_RATIO:
                union(a, b)
    members = {}
    for t in ents:
        members.setdefault(root(t), []).append(t)

    for it, ts in zip(items, toks):
        cands = [(is_known[t], df[t], -i, t) for i, t in enumerate(ts) if df[t] >= 2]
        best = max(cands) if cands else None
        if best:
            r = root(best[3])
            it["ent"], it["df"] = r, df[r]
            it["names"] = sorted(members[r], key=lambda t: -df[t])[:5]
        else:
            it["ent"], it["df"], it["names"] = None, 0, []


COUNT_PART_RE = re.compile(r"((?:\d[\d,.]*\s*억\s*)?(?:\d[\d,.]*\s*만\s*)?(?:\d[\d,.]*\s*천\s*)?(?:\d[\d,.]*)?)\s*여?\s*(?:명|건)")


def victim_counts(title):
    """제목 속 피해 규모 숫자: '8만839명'→80839, '1만7천 명'→17000, '1.7만명'→17000, '152만여건'→1520000"""
    out = []
    for m in COUNT_PART_RE.finditer(title):
        txt = m.group(1).replace(",", "").replace(" ", "")
        if not txt or not any(c.isdigit() for c in txt):
            continue
        total, rest = 0.0, txt
        try:
            for unit, mul in (("억", 10 ** 8), ("만", 10 ** 4), ("천", 10 ** 3)):
                if unit in rest:
                    head, rest = rest.split(unit, 1)
                    total += float(head or 1) * mul
            if rest:
                total += float(rest)
        except ValueError:
            continue
        if total >= 100:          # '3명', '2건' 같은 작은 숫자는 사건 구분에 쓰지 않음
            out.append(round(total))
    return out


def main_count(items):
    """묶음에서 가장 많이 나온 피해 숫자 (비슷한 숫자는 같은 것으로 셈: 8만839 ≈ 8만)"""
    nums = [n for it in items for n in victim_counts(it["title"])]
    if not nums:
        return None
    return max(nums, key=lambda a: sum(1 for b in nums if abs(a - b) <= 0.05 * max(a, b)))


def same_count(a, b):
    return a is not None and b is not None and abs(a - b) <= 0.05 * max(a, b)


def find_related(groups):
    """합치지는 않고 '관련'으로만 이어 둠: 두 이름이 함께 나온 제목이 있고, 대표 피해 숫자가 거의 같을 때
    (예: '산업인력공단' 8만839명 ← 'NCS·직무능력은행' 8만여명). 메시지에서 큰 사건 바로 아래 '↳ 관련'으로 표시.
    숫자만으로 합치면 별개 사건이 숨겨질 수 있어서, 사건은 따로 두고 나란히 보여주기만 함"""
    named = sorted([g for g in groups if g["key"]], key=lambda g: -len(g["items"]))
    for i, small in enumerate(named):
        small.setdefault("related", [])
        cs = main_count(small["items"])
        if cs is None:
            continue
        for big in named[:i]:                     # 더 큰 묶음 중 조건 맞는 첫 번째에 붙임
            if big.get("related_to") or not same_count(main_count(big["items"]), cs):
                continue
            nb, ns = big["orgs"] or [big["key"]], small["orgs"] or [small["key"]]
            both = any(any(same_name(t, n) for t in org_tokens(it["title"]) for n in nb)
                       and any(same_name(t, n) for t in org_tokens(it["title"]) for n in ns)
                       for it in big["items"] + small["items"])
            if both:
                small["related_to"] = big
                big.setdefault("related", []).append(small)
                break
    return groups


def cluster(items, known=()):
    """같은 사건끼리 묶음: 사건 이름이 같으면 한 묶음, 사건 이름이 없는 기사는 제목이 비슷할 때만 묶음"""
    for it in items:
        it["bg"] = bigrams(norm_title(it["title"]))
    pick_entities(items, known)
    groups = []
    # 많이 나온 사건 이름부터 묶어야 표기가 조금 다른 이름(현대카드서 등)이 큰 묶음으로 들어감
    for it in sorted(items, key=lambda x: -x["df"]):
        for g in groups:
            if it["ent"] and g["key"] and same_name(it["ent"], g["key"]):
                break
            if not it["ent"] and any(similar(it["bg"], o["bg"]) for o in g["items"][:15]):
                break
        else:
            g = {"key": it["ent"], "items": []}
            groups.append(g)
        g["items"].append(it)
    far = datetime.max.replace(tzinfo=timezone.utc)
    for g in groups:
        g["items"].sort(key=lambda x: x["date"] or far)
        names = [g["key"]] if g["key"] else []
        for it in g["items"]:
            names += [n for n in it.get("names", []) if n not in names]
        g["orgs"] = names[:5]
    return find_related(groups)


def new_follow_words(title, inc):
    """제목의 '단어' 중 후속 단어로 시작하는 것 (단어 경계를 넘는 오탐 방지: '사고 발생'≠'고발')"""
    words = [w.lower() for w in re.split(r"[^0-9A-Za-z가-힣]+", strip_tags(alias(title))) if w]
    hits = [f for f in FOLLOW_WORDS if any(w.startswith(f.lower()) for w in words)]
    return [f for f in hits if not any(f.lower() in o for o in inc["titles"])]


def name_in_titles(name, titles):
    """사건 이름이 저장된 제목(공백 없는 형태) 안에 들어 있는지 ('soop' in '단독soop해킹당했다…')"""
    n = _bare(name)
    return len(n) >= 2 and any(n in t for t in titles)


def match_incident(g, incidents):
    """이미 공유한 사건 중 같은 사건이 있으면 반환
    - 사건 이름이 같으면 같은 사건
    - 저장된 사건에 이름이 없으면(그때 기사가 1건뿐이라 이름을 못 정한 경우) 그 사건 제목 안에 지금 사건 이름이
      들어 있는지 확인 (13시 '[단독] SOOP 해킹당했다' 1건 → 17시 SOOP 기사 30건이 후속으로 묶이게)
    - 지금 사건에 이름이 없으면 제목 유사도로 판단"""
    if g["key"]:
        names = g.get("orgs") or [g["key"]]
        for inc in incidents:
            if any(same_name(g["key"], o) for o in inc["orgs"]):
                return inc
        for inc in incidents:   # 합쳐진 다른 이름으로도 확인 (예: 이번엔 'NCS'가 대표, 예전엔 '산업인력공단')
            if any(same_name(n, o) for n in names[1:] for o in inc["orgs"]):
                return inc
        for inc in incidents:
            if not inc["orgs"] and name_in_titles(g["key"], inc["titles"]):
                return inc
        return None
    for inc in incidents:
        if not inc["orgs"]:
            old = [bigrams(t) for t in inc["titles"][-20:]]
            if any(similar(it["bg"], b) for it in g["items"][:15] for b in old):
                return inc
    return None


# ── 텔레그램 ──
def tg_send(text):
    token = os.environ["TELEGRAM_BOT_TOKEN"].strip()
    chat = os.environ["TELEGRAM_LEAK_CHAT_ID"].strip()
    body = urllib.parse.urlencode({"chat_id": chat, "text": text, "parse_mode": "HTML",
                                   "disable_web_page_preview": "true"}).encode()
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    for attempt in range(2):
        try:
            urllib.request.urlopen(url, body, timeout=15)
            return
        except urllib.error.HTTPError as e:
            raise Exception(f"HTTP {e.code}: {e.read().decode('utf-8', 'replace')[:200]}")
        except (TimeoutError, urllib.error.URLError) as e:
            if attempt == 0:
                time.sleep(3)
                continue
            raise Exception(f"연결 실패: {e}")


def chunks(blocks, limit=3800):
    """텔레그램 한 메시지 4096자 제한 → 블록 단위로 나눔"""
    out, cur = [], ""
    for b in blocks:
        if cur and len(cur) + len(b) + 2 > limit:
            out.append(cur)
            cur = ""
        cur = f"{cur}\n\n{b}" if cur else b
    if cur:
        out.append(cur)
    return out


def line(i, g):
    rep, extra = g["rep"], len(g["items"]) - 1
    more = f", 외 {extra}건" if extra else ""
    return (f"{i}. <b>{html.escape(rep['title'])}</b> ({html.escape(rep['src'])}{more})\n"
            f"{html.escape(rep['link'])}")


def related_line(g):
    rep, extra = g["rep"], len(g["items"]) - 1
    more = f", 외 {extra}건" if extra else ""
    return (f"   ↳ 관련: {html.escape(rep['title'])} ({html.escape(rep['src'])}{more})\n"
            f"   {html.escape(rep['link'])}")


def render(groups):
    """번호 붙은 줄 + 바로 아래 '↳ 관련' 줄. 같은 목록 안에 있는 관련 묶음만 붙이고, 아니면 따로 번호"""
    inlist = {id(g) for g in groups}
    main = [g for g in groups if not (g.get("related_to") and id(g["related_to"]) in inlist)]
    out = []
    for i, g in enumerate(main, 1):
        rel = [r for r in g.get("related", []) if id(r) in inlist]
        out.append("\n".join([line(i, g)] + [related_line(r) for r in rel]))
    return out, len(main)


# ── 상태 ──
STATE_VERSION = 3


def load_state():
    if not os.path.exists(STATE_FILE):
        return {"v": STATE_VERSION, "last_slot": "", "last_sent_at": "", "urls": {}, "titles": [],
                "incidents": []}
    state = json.load(open(STATE_FILE, encoding="utf-8"))
    if state.get("v") is None:          # 맨 처음 방식(제목 앞쪽 단어) → 다시 묶기
        state["incidents"] = migrate_incidents(state["incidents"])
    elif state["v"] < STATE_VERSION:    # 사건 이름 중 지금 기준으로 일반 단어인 것만 지움
        for inc in state["incidents"]:  # (예: '위협', '토큰' 삭제 / 'nhn페이코', '현대카드' 유지)
            inc["orgs"] = [o for o in inc["orgs"] if org_tokens(o) == [o]]
        merge_nameless(state["incidents"])
    state["v"] = STATE_VERSION
    return state


def merge_nameless(incidents):
    """이름 없는 사건 중 제목에 다른 사건 이름이 들어 있는 것은 그 사건에 합침"""
    named = [i for i in incidents if i["orgs"]]
    for inc in [i for i in incidents if not i["orgs"]]:
        for n in named:
            if any(name_in_titles(o, inc["titles"]) for o in n["orgs"]):
                n["titles"] = (inc["titles"] + n["titles"])[-80:]
                n["ts"] = max(n["ts"], inc["ts"])
                incidents.remove(inc)
                break


def migrate_incidents(old):
    """예전 방식(제목 앞쪽 단어)으로 저장된 사건 기록을 새 방식(반복되는 기관명)으로 다시 묶음
    → 이미 공유한 현대카드·NHN페이코 같은 사건이 '새 사건'으로 다시 나오지 않게"""
    items = [{"title": inc.get("first", ""), "date": None, "_inc": inc} for inc in old if inc.get("first")]
    out = []
    for g in cluster(items):
        incs = [it["_inc"] for it in g["items"]]
        titles = [t for inc in incs for t in inc["titles"]]
        out.append({"orgs": g["orgs"], "ts": max(inc["ts"] for inc in incs),
                    "titles": titles[-80:], "first": g["items"][0]["title"]})
    return out


def prune(state, now_ts):
    day = 86400
    state["urls"] = {u: t for u, t in state["urls"].items() if t > now_ts - KEEP_URL_DAYS * day}
    state["titles"] = [x for x in state["titles"] if x[1] > now_ts - KEEP_TITLE_DAYS * day][-20000:]
    state["incidents"] = [x for x in state["incidents"] if x["ts"] > now_ts - KEEP_DAYS * day][-300:]


def due_slot(now):
    """지금 공유해야 할 시각(오늘 지난 공유 시각 중 가장 최근). 첫 공유 시각 전이면 None"""
    times = sorted(now.replace(hour=int(h), minute=int(m), second=0, microsecond=0)
                   for h, m in (x.split(":") for x in SLOTS))
    past = [t for t in times if t <= now]
    return past[-1] if past else None


def write_summary(lines):
    report = "\n".join(lines)
    print(report)
    path = os.getenv("GITHUB_STEP_SUMMARY")
    if path:
        with open(path, "a", encoding="utf-8") as f:
            f.write(report + "\n")


def main():
    now = datetime.now(KST)
    force = os.getenv("FORCE_SEND", "").lower() == "true"
    state = load_state()

    slot = due_slot(now)
    slot_key = slot.strftime("%Y-%m-%d %H:%M") if slot else ""
    # 예비 실행(한전 루프)은 공유 시각 + LEAK_MIN_DELAY분이 지나야 보냄
    # → 정시 실행(cron-job.org)이 먼저 보내면 예비 실행은 기록을 보고 건너뜀 (중복 공유 방지)
    delay = timedelta(minutes=int(os.getenv("LEAK_MIN_DELAY") or 0))
    if not force and (slot is None or state.get("last_slot") == slot_key or now < slot + delay):
        print(f"공유 시각 아님 (마지막 공유: {state.get('last_slot') or '없음'}) → 종료")
        return

    last = state.get("last_sent_at")
    since = datetime.fromisoformat(last) if last else now - FIRST_LOOKBACK
    since = max(since, now - MAX_LOOKBACK)

    # 1) 수집 → 2) 유출 기사만 → 3) 기간·이미 보낸 기사 제외
    raw = fetch_direct() + fetch_naver() + fetch_google()
    if not any(r == "성공" for _, r, _, _ in SOURCE_LOG):
        # 전부 실패했는데 "없음"을 보내고 기록하면 그 시간대 기사를 영영 놓침 → 기록 없이 종료, 다음 실행 때 재시도
        write_summary(["**모든 출처 요청 실패** → 이번엔 공유하지 않고 다음 실행 때 다시 시도", ""] +
                      [f"- {n}: {r} {note}" for n, r, _, note in SOURCE_LOG])
        raise SystemExit(1)
    # 이미 공유한 사건 이름 (후속 기사 판단용)
    known = [o for inc in state["incidents"] for o in inc["orgs"]]

    def is_target(title):
        """유출 기사이거나, 이미 공유한 사건 이름 + 해킹·유출 단어가 있는 후속 기사
        (예: '현대카드 해킹, 금감원 현장검사 착수'는 개인정보 단어가 없어도 후속 기사로 인정)"""
        if is_leak(title):
            return True
        if (EXCLUDE_OPINION and OPINION_RE.search(title)) or not INC_RE.search(title):
            return False
        return any(same_name(t, k) for t in org_tokens(title) for k in known)

    seen_urls, seen_titles = state["urls"], {t for t, _ in state["titles"]}
    items, batch_urls, batch_titles = [], set(), set()
    leak_n = 0
    dropped = {"커뮤니티 글": [], "발행일 없음": [], "주소 날짜 오래됨": []}
    for it in raw:
        if not it["link"] or not is_target(it["title"]):
            continue
        leak_n += 1
        if is_community(it):                       # ….jpg 제목, 커뮤니티·블로그 글
            dropped["커뮤니티 글"].append(it)
            continue
        if not it["date"]:                         # 발행일을 알 수 없는 기사
            dropped["발행일 없음"].append(it)
            continue
        if it["date"] < since - timedelta(minutes=10):
            continue
        ud = url_date(it["link"])                  # 주소 속 날짜로 한 번 더 확인 (/2026/10/24/ 등)
        if ud and ud < datetime.now(KST) - timedelta(days=MAX_URL_AGE_DAYS):
            dropped["주소 날짜 오래됨"].append(it)
            continue
        nt = norm_title(it["title"])
        if it["url"] in seen_urls or nt in seen_titles or it["url"] in batch_urls or nt in batch_titles:
            continue
        batch_urls.add(it["url"])
        batch_titles.add(nt)
        items.append(it)
    far = datetime.max.replace(tzinfo=timezone.utc)
    items.sort(key=lambda x: x["date"] or far)

    # 4) 같은 사건 묶기 → 5) 이미 공유한 사건인지 확인
    new_groups, follow_groups, hidden, hidden_groups = [], [], 0, []
    for g in cluster(items, known):
        g["rep"] = min(g["items"], key=lambda x: rep_key(x, far))
        inc = match_incident(g, state["incidents"])
        if inc is None:
            new_groups.append(g)
            continue
        g["inc"] = inc
        # 그 사건에서 처음 나온 후속 단어(조사·과징금·소송 등)가 있는 기사 = 새 소식 → 1줄
        fresh = [x for x in g["items"] if new_follow_words(x["title"], inc)]
        if SHOW_FOLLOWUP and fresh:
            g["rep"] = min(fresh, key=lambda x: rep_key(x, far))
            follow_groups.append(g)
        else:
            hidden += 1
            hidden_groups.append(g)

    new_groups.sort(key=lambda g: -len(g["items"]))      # 많이 보도된 사건 먼저
    follow_groups.sort(key=lambda g: -len(g["items"]))
    show_new, show_follow = new_groups, follow_groups   # 개수 제한 없이 전부 (길면 메시지만 나눠 보냄)

    # 6) 메시지
    new_blocks, n_new = render(show_new)
    follow_blocks, n_follow = render(show_follow)
    head = (f"🛡 <b>개인정보 유출 기사</b> {now.strftime('%m/%d %H:%M')}\n"
            f"<i>{since.astimezone(KST).strftime('%m/%d %H:%M')} 이후 · "
            f"새 사건 {n_new}건 · 후속 {n_follow}건</i>")
    blocks = [head] + new_blocks
    if show_follow:
        blocks.append("🔁 <b>후속 보도</b> (이미 공유한 사건의 새 소식)")
        blocks += follow_blocks
    if not show_new and not show_follow:
        blocks.append("새로 올라온 유출 기사가 없습니다.")

    sent_ok, err = False, ""
    if show_new or show_follow or SEND_EMPTY:
        try:
            for msg in chunks(blocks):
                tg_send(msg)
                time.sleep(1)
            sent_ok = True
        except Exception as e:
            err = str(e)[:200]

    # 7) 기록 (전송 실패 시 기록하지 않음 → 다음 실행 때 다시 시도)
    if sent_ok or not (show_new or show_follow or SEND_EMPTY):
        ts = now.timestamp()
        for it in items:   # 묶여서 "외 N건"으로 들어간 기사까지 모두 기록
            state["urls"][it["url"]] = ts
            state["titles"].append([norm_title(it["title"]), ts])
        for g in new_groups:
            state["incidents"].append({"orgs": g["orgs"], "ts": ts,
                                       "titles": [norm_title(x["title"]) for x in g["items"][:30]],
                                       "first": g["rep"]["title"]})
        for g in follow_groups + hidden_groups:
            if g["key"] and not g["inc"]["orgs"]:
                g["inc"]["orgs"] = [g["key"]]
            g["inc"]["ts"] = ts
            g["inc"]["titles"] = (g["inc"]["titles"] +
                                  [norm_title(x["title"]) for x in g["items"][:30]])[-80:]
        state["last_slot"] = slot_key if slot else state.get("last_slot", "")
        state["last_sent_at"] = now.isoformat()
        prune(state, ts)
        json.dump(state, open(STATE_FILE, "w", encoding="utf-8"), ensure_ascii=False)

    # 8) 실행 결과 (Actions Summary)
    lines = [f"**요약** 수집 {len(raw)} · 유출 기사 {leak_n} · 신규 기사 {len(items)} · "
             f"새 사건 {len(new_groups)} · 후속 {len(follow_groups)} · 반복이라 숨김 {hidden} · "
             f"전송 {'성공' if sent_ok else '실패: ' + err if err else '안 함'}", "",
             "## 출처별 결과", "", "| 출처 | 결과 | 받은 기사 | 비고 |", "|---|---|---|---|"]
    lines += [f"| {n} | {r} | {c} | {note} |" for n, r, c, note in SOURCE_LOG]
    lines += ["", "## 새 사건", ""]
    lines += [("  - ↳ 관련: " if g.get("related_to") else "- ") +
              f"{g['rep']['title']} ({g['rep']['src']}, 외 {len(g['items']) - 1}건)" for g in new_groups] or ["없음"]
    lines += ["", "## 후속 보도", ""]
    lines += [f"- {g['rep']['title']} ({g['rep']['src']}, 외 {len(g['items']) - 1}건)"
              for g in follow_groups] or ["없음"]
    # 걸러낸 기사 (잘못 걸러진 게 없는지 확인용)
    lines += ["", "## 걸러낸 기사", ""]
    for why, lst in dropped.items():
        lines += [f"- **{why}** {len(lst)}건"]
        lines += [f"  - {x['title']} ({x['src']}, {x['link'][:80]})" for x in lst[:15]]
    write_summary(lines)
    if err:
        raise SystemExit(f"텔레그램 전송 실패: {err}")


if __name__ == "__main__":
    main()
