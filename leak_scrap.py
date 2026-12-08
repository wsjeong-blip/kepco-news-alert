"""개인정보 유출 기사 모음 → 텔레그램 (하루 5번 정리해서 공유)
- 공유 시각: 09·11·14·16·18시 (KST). 직전 공유 이후 새로 나온 유출 기사만 대상
- 같은 사건(언론사만 다르고 내용이 같은 기사)은 대표 1건 + "외 N건"으로 묶음
- 이미 공유한 사건의 기사는 숨기고, 새 내용이 있으면 "🔁 후속 보도"로 1줄만 표시
- 수집 함수·언론사 목록은 kepco_alert.py 것을 그대로 사용

환경변수
  TELEGRAM_BOT_TOKEN, TELEGRAM_LEAK_CHAT_ID  (필수: 워크플로에서 pipc_alert_bot 토큰을 넣어줌)
  NAVER_CLIENT_ID, NAVER_CLIENT_SECRET       (선택: 없으면 네이버는 건너뜀)
  FORCE_SEND=true                            (선택: 공유 시각과 상관없이 지금 바로 공유)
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
SLOTS = [9, 11, 14, 16, 18]          # 공유 시각 (KST, 시 단위)
KEEP_DAYS = 7                        # 공유한 기사·사건을 기억하는 기간
FIRST_LOOKBACK = timedelta(hours=12)  # 첫 실행 때 거슬러 올라갈 시간
MAX_LOOKBACK = timedelta(hours=24)   # 아무리 오래 쉬었어도 이 이상은 안 거슬러 올라감
SIMILAR_TITLE = 0.5                  # 제목 글자쌍 유사도 (0~1, 높을수록 엄격)
SHOW_FOLLOWUP = True                 # False면 이미 공유한 사건은 완전히 숨김
SEND_EMPTY = True                    # 새 기사가 없어도 "없음" 메시지를 보낼지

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
           "개인정보보호위원회": "개보위", "개인정보위": "개보위", "우정사업본부": "우체국"}
# 기관명이 아닌 흔한 단어 (이 단어로 시작하는 토큰은 기관명으로 보지 않음)
GENERIC = """개인 정보 고객 회원 이용자 주민 계좌 카드 번호 유출 해킹 해커 털 뚫 샜 새나 새어 탈취 노출
랜섬 다크웹 텔레그램 pg 밴사 침해 사이버 보안 피해 2차 사고 조사 착수 단독 속보 종합 포토 특징주 이슈 심층 기획
확인 우려 대책 보상 보험 사과 대국민 또 이번 결국 잇단 잇따 줄줄 연이 이어 공공 기관 공기업 기업 정부 국민
금융 명의 도용 스미싱 피싱 보이스 개보위 경찰 수사 과징금 소송 집단 청문 국회 의원 직원 포함 까지 가능
논란 의혹 협상 판매 거래 매물 건당 현장 점검 총력 선제 방지 예방 강화 체계 관리 실태 전면 개편 올해 최대
역대 사상 수십 수백 수천 사실 전격 긴급 비상 불안 확산 파문 파장 후폭풍 여파 하락 급락 주가 증시 대응
신고 통지 안내 주의 당부 의뢰 처분 제재 부과 검토 추진 마련 가동 시행 지원 제공 무상 무료 차단 방어
조치 발생 정황 주장 의심 추정 등장 게시 공개 확보 사칭 악성 메일 문자 시스템 서버 홈페이지 사이트 앱
전산 내부 외부 공격 감염 데이터 자료 민감 금융사기 신용 서비스 이용권 고객사 협력사 자회사 계열사
한국 국내 전국 국가 기반 시설 대규모 대량 무더기 대거 전체 일부 약 여건 여명 만명 만건 명분 건 명
뉴스 기자 사설 칼럼 데스크 만평 오늘 어제 내일 지난 이번엔 이달 지난달 한달 두달 닷새 사흘 이틀
올라온 올라와 있어 있다 없다 허위 가짜 유도 여러 디지털 플랫폼 기승 이름 전화번호 주소 연락처 이메일
암호화 평문 상태 항목 내용 경위 원인 경로 책임 통감 사장 대표 회장 장관 위원장 청장""".split()

GENERIC_PREFIX = tuple(GENERIC)


def _re(words):
    return re.compile("|".join(sorted(map(re.escape, words), key=len, reverse=True)), re.IGNORECASE)


PII_RE, STRICT_RE, INC_RE = _re(PII), _re(STRICT_PII), _re(INCIDENT)
HACK_RE, DMG_RE, EXCL_RE, NOISE_RE = _re(HACK), _re(HACK_DAMAGE), _re(EXCLUDE), _re(NOISE)
ALIAS_RE = _re(ALIASES)


LEAK_VERB_RE = re.compile(r"유출|털렸|털려|털린|탈취|샜|새나가|새어나")
COUNT_RE = re.compile(r"\d[\d,.]*\s*(만|천|억)?\s*(여)?\s*(건|명)")


def is_leak(title):
    """제목만 보고 개인정보 유출·해킹 기사인지 판단"""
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


def org_tokens(title, top=2):
    """제목에서 기관·회사 이름으로 보이는 단어를 앞에서부터 top개 추림 (흔한 단어·숫자 제외)
    → '올리브영 고객정보도 해킹…한전 메뉴판까지'는 올리브영 사건으로 분류"""
    out = []
    for w in re.split(r"[^0-9A-Za-z가-힣]+", strip_tags(alias(title))):
        w = w.lower()
        if len(w) < 2 or w[0].isdigit() or w.startswith(GENERIC_PREFIX) or w in out:
            continue
        out.append(w)
    return out[:top]


def same_name(x, y):
    """'한전'↔'한전서', '우체국'↔'우체국도', '저축은행'↔'하나저축은행'을 같은 이름으로 봄"""
    s, l = (x, y) if len(x) <= len(y) else (y, x)
    return (len(s) >= 2 and l.startswith(s)) or (len(s) >= 3 and s in l)


def orgs_match(item_orgs, group_orgs):
    """제목의 첫 번째 기관명이 사건의 기관명과 같으면 같은 사건
    (뒤에 곁들여 언급된 기관은 보지 않음: '올리브영도 해킹…한전 메뉴판까지' → 올리브영 사건)"""
    return bool(item_orgs) and any(same_name(item_orgs[0], g) for g in group_orgs)


# ── 수집 ──
SOURCE_LOG = []


def log_source(name, ok, n=0, note=""):
    SOURCE_LOG.append((name, "성공" if ok else "실패", n, note))
    print(f"{name}: {'성공' if ok else '실패'} {n}건 {note}", flush=True)


def item(title, link, dom, date, via, src_name=None):
    return {"title": title, "link": link, "url": norm_url(link), "outlet": dom, "date": date,
            "via": via, "src": src_name or OUTLETS.get(dom, ("기타 언론",))[0]}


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
                dom = outlet_of(src.get("url") if src is not None else "") or "_other"
                title = clean(it.findtext("title"))
                sname = clean(src.text) if src is not None else ""
                if sname and title.endswith(" - " + sname):
                    title = title[: -len(sname) - 3]
                items.append(item(title, (it.findtext("link") or "").strip(), dom,
                                  parse_date(it.findtext("pubDate")), "구글", sname or None))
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


def same_incident(item_orgs, item_bgs, group_orgs, group_bgs):
    """같은 사건인지 판단
    - 기관명이 같으면 같은 사건
    - 둘 다 기관명이 있는데 서로 다르면 다른 사건 (제목 형식이 비슷해도: 'A몰 1만명 유출' ≠ 'B카드 5만명 유출')
    - 한쪽에 기관명이 없으면 제목 유사도로 판단"""
    if orgs_match(item_orgs, group_orgs):
        return True
    if item_orgs and group_orgs:
        return False
    return any(similar(a, b) for a in item_bgs for b in group_bgs)


def cluster(items):
    """같은 사건끼리 묶음: 제목이 비슷하거나, 기관·회사 이름이 같으면 같은 사건"""
    groups = []
    for it in items:
        it["bg"], it["orgs"] = bigrams(norm_title(it["title"])), org_tokens(it["title"])
        for g in groups:
            if same_incident(it["orgs"], [it["bg"]], g["orgs"], [o["bg"] for o in g["items"][:15]]):
                g["items"].append(it)
                if not g["orgs"]:
                    g["orgs"] = list(it["orgs"])
                break
        else:   # 처음 보는 사건 → 첫 기사의 기관명을 사건 이름으로 고정 (연쇄 병합 방지)
            groups.append({"items": [it], "orgs": list(it["orgs"])})
    return groups


def new_follow_words(title, inc):
    """제목의 '단어' 중 후속 단어로 시작하는 것 (단어 경계를 넘는 오탐 방지: '사고 발생'≠'고발')"""
    words = [w.lower() for w in re.split(r"[^0-9A-Za-z가-힣]+", strip_tags(alias(title))) if w]
    hits = [f for f in FOLLOW_WORDS if any(w.startswith(f.lower()) for w in words)]
    return [f for f in hits if not any(f.lower() in o for o in inc["titles"])]


def match_incident(g, incidents):
    """이미 공유한 사건 중 같은 사건이 있으면 반환"""
    for inc in incidents:
        if same_incident(g["orgs"], [it["bg"] for it in g["items"][:15]],
                         inc["orgs"], [bigrams(t) for t in inc["titles"][-20:]]):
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


# ── 상태 ──
def load_state():
    if not os.path.exists(STATE_FILE):
        return {"last_slot": "", "last_sent_at": "", "urls": {}, "titles": [], "incidents": []}
    return json.load(open(STATE_FILE, encoding="utf-8"))


def prune(state, now_ts):
    cut = now_ts - KEEP_DAYS * 86400
    state["urls"] = {u: t for u, t in state["urls"].items() if t > cut}
    state["titles"] = [x for x in state["titles"] if x[1] > cut][-3000:]
    state["incidents"] = [x for x in state["incidents"] if x["ts"] > cut][-300:]


def due_slot(now):
    """지금 공유해야 할 시각(오늘 지난 공유 시각 중 가장 최근). 9시 전이면 None"""
    past = [h for h in SLOTS if now.hour >= h]
    return now.replace(hour=past[-1], minute=0, second=0, microsecond=0) if past else None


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
    slot_key = slot.strftime("%Y-%m-%d %H") if slot else ""
    if not force and (slot is None or state.get("last_slot") == slot_key):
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
    seen_urls, seen_titles = state["urls"], {t for t, _ in state["titles"]}
    items, batch_urls, batch_titles = [], set(), set()
    leak_n = 0
    for it in raw:
        if not it["link"] or not is_leak(it["title"]):
            continue
        leak_n += 1
        if it["date"] and it["date"] < since - timedelta(minutes=10):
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
    new_groups, follow_groups, hidden = [], [], 0
    for g in cluster(items):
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

    new_groups.sort(key=lambda g: -len(g["items"]))      # 많이 보도된 사건 먼저
    follow_groups.sort(key=lambda g: -len(g["items"]))
    show_new, show_follow = new_groups, follow_groups   # 개수 제한 없이 전부 (길면 메시지만 나눠 보냄)

    # 6) 메시지
    head = (f"🛡 <b>개인정보 유출 기사</b> {now.strftime('%m/%d %H:%M')}\n"
            f"<i>{since.astimezone(KST).strftime('%m/%d %H:%M')} 이후 · "
            f"새 사건 {len(new_groups)}건 · 후속 {len(follow_groups)}건</i>")
    blocks = [head]
    blocks += [line(i, g) for i, g in enumerate(show_new, 1)]
    if show_follow:
        blocks.append("🔁 <b>후속 보도</b> (이미 공유한 사건의 새 소식)")
        blocks += [line(i, g) for i, g in enumerate(show_follow, 1)]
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
        for g in follow_groups:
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
    lines += [f"- {g['rep']['title']} ({g['rep']['src']}, 외 {len(g['items']) - 1}건)"
              for g in new_groups] or ["없음"]
    lines += ["", "## 후속 보도", ""]
    lines += [f"- {g['rep']['title']} ({g['rep']['src']}, 외 {len(g['items']) - 1}건)"
              for g in follow_groups] or ["없음"]
    write_summary(lines)
    if err:
        raise SystemExit(f"텔레그램 전송 실패: {err}")


if __name__ == "__main__":
    main()
