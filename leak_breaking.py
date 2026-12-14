"""개인정보 유출 속보 알림 → 텔레그램 (24시간, 사건마다 처음 1번만 즉시)
- 대상: 유출 기사 중 제목에 단독·속보·1보·특종이 있거나, '긴급'이 털린 사건·정부 대응에 쓰인 기사
- 같은 사건은 7일 동안 1번만 알림 (다른 언론사의 같은 사건 속보는 안 보냄 → 정기 공유에서 확인)
- 실행: cron-job.org가 5분마다 leak-breaking.yml을 실행 (GitHub 자체 예약은 쓰지 않음)
- 수집·필터·사건 묶기는 leak_scrap.py의 것을 그대로 사용, 기록은 breaking_seen.json에 따로 저장

환경변수
  TELEGRAM_BOT_TOKEN, TELEGRAM_LEAK_CHAT_ID  (필수: 유출 기사 방과 같은 봇·방)
  NAVER_CLIENT_ID, NAVER_CLIENT_SECRET       (선택)
"""
import html
import json
import os
import re
import time
from datetime import datetime, timedelta

import leak_scrap as L

STATE_FILE = "breaking_seen.json"

# ── 자주 바꾸는 설정 ──
KEEP_DAYS = 7                       # 알림 보낸 사건을 기억하는 기간 (이 기간 동안 같은 사건은 다시 안 보냄)
KEEP_TITLE_DAYS = 90                # 알림 보낸 기사 제목을 기억하는 기간
MAX_AGE = timedelta(hours=3)        # 발행 후 이 시간이 지난 기사는 속보로 안 보냄 (늦게 검색된 옛 기사 방지)

# 이 단어가 제목 어디에든 있으면 속보 (단독주택·1보다 같은 오탐 방지 포함)
BREAKING_RE = re.compile(r"단독(?!주택|으로|적|형|\s*대표)|속보|(?<![\d.])1보(?!다)|특종")
# '긴급'은 털린 사건·정부 대응일 때만 인정. 아래 단어가 함께 있으면 제외 (위협·우려·패치 얘기, 분석 기사)
URGENT_RE = re.compile(r"긴급")
URGENT_EXCLUDE_RE = re.compile(r"위협|우려|패치|업데이트|취약점|권고|분석|주의보|가능성|예방법")


def breaking_reason(title):
    """속보 대상이면 이유('단독' 등)를, 아니면 None"""
    m = BREAKING_RE.search(title)
    if m:
        return m.group(0)
    if URGENT_RE.search(title) and not URGENT_EXCLUDE_RE.search(title):
        return "긴급"
    return None


# ── 기록 ──
def load_state():
    if not os.path.exists(STATE_FILE):
        return {"v": 1, "titles": [], "incidents": [], "sent": []}
    return json.load(open(STATE_FILE, encoding="utf-8"))


def prune(state, now_ts):
    day = 86400
    state["titles"] = [x for x in state["titles"] if x[1] > now_ts - KEEP_TITLE_DAYS * day][-20000:]
    state["incidents"] = [x for x in state["incidents"] if x["ts"] > now_ts - KEEP_DAYS * day][-500:]
    state["sent"] = [x for x in state["sent"] if x["ts"] > now_ts - KEEP_DAYS * day][-500:]


def match_sent(it, incidents):
    """이미 알림 보낸 사건이면 그 사건을 반환
    - 사건 이름이 같거나 (현대카드 ↔ 현대카드서)
    - 이름 없이 저장된 사건의 제목 안에 지금 기사 이름이 들어 있거나
    - 지금 기사에 이름이 없으면, 제목 속 기관명 후보(3자 이상)가 저장된 제목에 있거나 제목이 비슷하면"""
    key = it.get("ent")
    for inc in incidents:
        if key and any(L.same_name(key, o) for o in inc["orgs"]):
            return inc
    for inc in incidents:
        if key and not inc["orgs"] and L.name_in_titles(key, inc["titles"]):
            return inc
        if not key:
            cands = [t for t in L.org_tokens(it["title"]) if len(L._bare(t)) >= 3]
            if any(L.name_in_titles(t, inc["titles"]) for t in cands):
                return inc
            if any(L.similar(it["bg"], L.bigrams(t)) for t in inc["titles"][-20:]):
                return inc
    return None


def message(it, reason):
    when = it["date"].astimezone(L.KST).strftime("%m/%d %H:%M") if it["date"] else ""
    return (f"🚨 <b>{html.escape(it['title'])}</b>\n"
            f"{html.escape(it['src'])} · {when}\n"
            f"{html.escape(it['link'])}")


def main():
    now = datetime.now(L.KST)
    state = load_state()

    raw = L.fetch_direct() + L.fetch_naver() + L.fetch_google()
    if not any(r == "성공" for _, r, _, _ in L.SOURCE_LOG):
        L.write_summary(["**모든 출처 요청 실패** → 다음 실행 때 다시 시도", ""] +
                        [f"- {n}: {r} {note}" for n, r, _, note in L.SOURCE_LOG])
        raise SystemExit(1)

    # 1) 최근 유출 기사만 (커뮤니티 글·발행일 없음·주소 날짜 오래됨·발행 3시간 초과 제외)
    seen_titles = {t for t, _ in state["titles"]}
    recent, urls = [], set()
    for it in raw:
        if not it["link"] or not L.is_leak(it["title"]) or L.is_community(it) or not it["date"]:
            continue
        if now - it["date"] > MAX_AGE:
            continue
        ud = L.url_date(it["link"])
        if ud and ud < now - timedelta(days=L.MAX_URL_AGE_DAYS):
            continue
        if it["url"] in urls:
            continue
        urls.add(it["url"])
        recent.append(it)

    # 2) 사건 이름 정하기: 속보 기사만이 아니라 최근 유출 기사 전체를 놓고 반복되는 기관명을 찾음
    #    (속보 1건만 보면 이름이 안 잡혀서, 같은 사건 다른 언론사 속보를 구분하지 못하기 때문)
    known = [o for inc in state["incidents"] for o in inc["orgs"]]
    for it in recent:
        it["bg"] = L.bigrams(L.norm_title(it["title"]))
    L.pick_entities(recent, known)

    # 3) 속보 대상 → 이미 보낸 사건 제외 → 이번 실행 안에서도 사건당 1건
    cands = [it for it in recent if breaking_reason(it["title"])
             and L.norm_title(it["title"]) not in seen_titles]
    far = datetime.max.replace(tzinfo=L.KST)
    cands.sort(key=lambda x: (x["date"] or far, L.rep_key(x, far)))   # 먼저 나온 기사부터
    to_send, skipped = [], []
    for it in cands:
        inc = match_sent(it, state["incidents"] + [x["_inc"] for x in to_send])
        if inc:
            skipped.append((it, inc.get("first", "")))
            continue
        it["_inc"] = {"orgs": [it["ent"]] if it["ent"] else [], "titles": [L.norm_title(it["title"])],
                      "ts": now.timestamp(), "first": it["title"]}
        to_send.append(it)

    # 4) 전송 (실패한 기사는 기록하지 않음 → 다음 실행 때 다시 시도)
    sent, errors = [], []
    for it in to_send:
        try:
            L.tg_send(message(it, breaking_reason(it["title"])))
            sent.append(it)
            time.sleep(1)
        except Exception as e:
            errors.append(str(e)[:200])
            break

    # 5) 기록: 보낸 게 있을 때만 파일을 바꿈 (5분마다 저장소 커밋이 쌓이지 않게)
    if sent:
        ts = now.timestamp()
        for it in sent:
            state["incidents"].append(it["_inc"])
            state["titles"].append([L.norm_title(it["title"]), ts])
            state["sent"].append({"ts": ts, "title": it["title"], "src": it["src"],
                                  "reason": breaking_reason(it["title"]), "name": it["ent"]})
        prune(state, ts)
        json.dump(state, open(STATE_FILE, "w", encoding="utf-8"), ensure_ascii=False)

    # 6) 실행 결과 (Actions Summary)
    lines = [f"**요약** 최근 유출 기사 {len(recent)} · 속보 후보 {len(cands)} · 전송 {len(sent)} · "
             f"이미 보낸 사건이라 건너뜀 {len(skipped)}" + (f" · 전송 오류 {errors[0]}" if errors else ""), "",
             "## 보낸 속보", ""]
    lines += [f"- [{breaking_reason(it['title'])}] {it['title']} ({it['src']}) · 사건 이름: {it['ent']}"
              for it in sent] or ["없음"]
    lines += ["", "## 같은 사건이라 건너뛴 속보", ""]
    lines += [f"- {it['title']} ({it['src']}) → 이전 알림: {first}" for it, first in skipped] or ["없음"]
    lines += ["", "## 출처별 결과", "", "| 출처 | 결과 | 받은 기사 | 비고 |", "|---|---|---|---|"]
    lines += [f"| {n} | {r} | {c} | {note} |" for n, r, c, note in L.SOURCE_LOG]
    L.write_summary(lines)
    if errors:
        raise SystemExit(f"텔레그램 전송 실패: {errors[0]}")


if __name__ == "__main__":
    main()
