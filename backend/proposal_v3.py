"""맞춤제안서 v3 — 인계 자료에 「제안서 재료(facts)」와 「문장(copy)」을 붙인다 (2026-10-26).

부르는 곳: main.py `/api/sales-bundle` 보관 직전 — payload 에 `v3: true` 가 있을 때만.
⚠️ 무엇이 실패해도 **인계 자체는 막지 않는다** — 원래 자료를 그대로 보관하고,
   제안서 화면은 facts 가 없으면 「자료를 다시 받아 주세요」로 안내한다.
⚠️ 표준 라이브러리만 쓴다(배포 게이트 환경에 fastapi·anthropic 이 없다).
"""
import logging
import os

import proposal_copy
import proposal_facts

logger = logging.getLogger(__name__)


# 문장 판본 — 3: 2026-12-17 쉬운 말 2차(키워드 확장 · 공략 키워드 · 이탈 단계 문장).
# 전산 제안서 화면은 이 값이 3 이상인 묶음에만 장표 고정 글자(영어 소제목 · 화살표)를 우리말로 바꿔 보여 준다.
# 그 전에 만든 묶음은 값이 없어 종전 글자 그대로 — 문장을 바꾸면 이 값을 올리고 전산 쪽과 맞춘다.
COPY_WORDING = 3
MAX_MAN = 10_000_000  # 만원 — 1천억 원. 그보다 크면 잘못 넣은 값으로 보고 버린다.


def clean_inputs(raw):
    """직원이 보고서 칸에서 넣은 월 매출·월 광고비(만원) — 양수 숫자만 남긴다. 없으면 None."""
    if not isinstance(raw, dict):
        return None
    out = {}
    for k in ("salesMan", "adMan"):
        v = raw.get(k)
        if isinstance(v, bool):
            continue
        try:
            n = float(v)
        except (TypeError, ValueError):
            continue
        if n == n and 0 < n <= MAX_MAN:
            out[k] = int(round(n))
    return out or None


#: 쇼핑인사이트를 다시 받을 때 「분류 인기 키워드」 후보로 넘기는 연관 키워드 수(데이터랩은 한 번에 5개씩 · 10개까지 본다).
REFILL_RELATED = 10


def _related_for_refill(payload):
    rows = []
    rel = payload.get("related") if isinstance(payload.get("related"), dict) else {}
    for it in (rel.get("related_keywords") or []):
        if not isinstance(it, dict) or not str(it.get("keyword") or "").strip():
            continue
        vol = proposal_facts.to_int(it.get("totalVolume"))
        if vol is None:
            vol = (proposal_facts.to_int(it.get("monthlyPcQcCnt")) or 0) + (proposal_facts.to_int(it.get("monthlyMobileQcCnt")) or 0)
        rows.append({"keyword": str(it["keyword"]).strip(), "totalVolume": vol})
    rows.sort(key=lambda r: -(r["totalVolume"] or 0))
    return rows[:REFILL_RELATED]


def add_fetched(out, fetch):
    """서버가 더 받아 붙이는 자료(2026-12-14 영업팀 요청). ``out`` 을 그 자리에서 채운다. 무엇이 실패해도 예외를 내지 않는다.

    ① searchTrend — 네이버 통합검색 월별 13개월 · 일별 28일. 제안서의 「월별 검색 지수」「요일별 검색 지수」가 이것을 쓴다.
       (종전: 쇼핑인사이트만 썼고, 상품 분류를 못 읽으면 기본 분류로 재서 곰탕이 「5월·9월」로 나갔다.)
    ② datalab — 화면이 분류를 못 읽어 기본 분류로 잰 것(categoryDefaulted)이거나 아예 없으면,
       상세페이지에서 읽은 분류로 쇼핑인사이트를 다시 받는다(성별·연령·분류 인기 키워드).
       ⚠️ 그 분류를 쇼핑인사이트 분류 코드로 바꿀 수 없으면(``category_known`` 이 False) **다시 받지 않는다** —
          받으면 또 기본 분류로 재게 되고, 그 값에 「올바른 분류로 받았다」는 표시가 붙는다(2026-12-14 검증 지적).
       월별·요일 추이를 ①에서 이미 받았으면 쇼핑인사이트의 같은 지표는 건너뛴다(``skip`` — 호출 2회 절약).
    ``fetch`` = {"search_months": f(kw), "search_days": f(kw), "datalab": f(kw, c1, c2, c3, related, skip),
                 "category_known": f(c1) -> bool} — 없는 것은 건너뛴다(``category_known`` 이 없으면 가리지 않는다).

    데이터랩 요청 수(재사용 자료가 없을 때 · 제안서 한 건) — **재시도를 빼고 센 요청 수**다
      · 평소(화면이 분류를 읽은 자료)      — 통합검색 2건(월별 1 · 일별 1)
      · 화면이 분류를 못 읽은 자료를 다시 받을 때 — 위 2건 + 쇼핑인사이트 성별 1 · 연령 1 · 분류 인기 키워드 2~4 = **6~8건**
        (통합검색 추이를 못 받았으면 추이 1 · 요일 1 이 더해져 최대 10건)
      · 재시도 — 요청 한 건은 일시 오류(429 · 연결 오류)면 다시 보낸다(쇼핑인사이트 최대 3번 더 · 통합검색 최대 2번 더).
        그래서 실제 보내기는 요청 수보다 많을 수 있다(전부 한 번씩 막히면 10건이 20번). 하루 한도 소진 응답(010)은 다시 보내지 않는다.
      · 분류 코드 찾기 — 중·소분류 이름을 코드로 바꾸려고 분류 목록을 1~2번 더 읽는다(데이터랩 열쇠를 쓰지 않는 조회 · 찾은 코드는 재사용).
      · 통합검색 전용 열쇠(DATALAB_SEARCH_CLIENT_ID)가 있으면 쇼핑인사이트와 하루 한도(각 1,000건)를 따로 쓴다(없으면 같은 열쇠 · 같은 한도).
      같은 키워드 · 분류는 24시간 재사용한다. 하루 한도가 바닥나면 datalab 쪽 가드가 요청을 보내지 않고 빈 값을 돌려주며,
      그 칸은 「미확인」이 된다 — 받지 못한 값을 0 으로 채우지 않고, 보관하지도 않고, 「다시 받았다」 표시도 붙이지 않는다
      (분류 인기 키워드 포함 · 독립 확인 2차 L4 · tests/test_category_popular_keywords.py).
    """
    if not isinstance(fetch, dict):
        return
    kw = str(out.get("keyword") or "").strip()
    if not kw:
        return
    st = dict(out["searchTrend"]) if isinstance(out.get("searchTrend"), dict) else {}
    for key, name in (("months", "search_months"), ("days", "search_days")):
        fn = fetch.get(name)
        if st.get(key) or not callable(fn):
            continue
        try:
            got = fn(kw)
            if isinstance(got, dict) and isinstance(got.get(key), list) and got[key]:
                st[key] = got[key]
        except Exception as e:
            logger.warning(f"[제안서v3] 통합검색 추이({key}) 받기 실패 — 그 칸은 미확인으로: {type(e).__name__}")
    if st:
        out["searchTrend"] = st
    dl = out.get("datalab")
    fn = fetch.get("datalab")
    if callable(fn) and (not isinstance(dl, dict) or not dl or dl.get("categoryDefaulted")):
        try:
            cats = proposal_facts.category_levels(out)
            known = fetch.get("category_known")
            if cats and callable(known) and not known(cats[0]):
                cats = []   # 코드로 바꿀 수 없는 분류 — 다시 받아도 기본 분류로 잰다. 받지 않고 「기본 분류로 쟀다」 표시를 그대로 둔다
            if cats:
                c1, c2, c3 = (cats + ["", "", ""])[:3]
                skip = tuple(name for name, key in (("trend", "months"), ("weekday", "days")) if st.get(key))
                fresh = fn(kw, c1, c2, c3, _related_for_refill(out), skip)
                if isinstance(fresh, dict) and any(fresh.get(k) for k in ("trend", "weekday", "gender", "age", "categoryKeywords")):
                    fresh = dict(fresh)
                    fresh.pop("categoryDefaulted", None)
                    fresh["categoryRefilled"] = c1   # 서버가 상세페이지 분류로 다시 받았다는 표시
                    out["datalab"] = fresh
        except Exception as e:
            logger.warning(f"[제안서v3] 쇼핑인사이트 다시 받기 실패 — 그 칸은 미확인으로: {type(e).__name__}")


def enrich(payload, api_key=None, client=None, now=None, fetch=None):
    """payload 를 고치지 않고 facts·copy 를 붙인 **새 dict** 를 돌려준다. v3 가 아니면 그대로.

    ``fetch`` 를 주면 통합검색 추이 · 올바른 분류의 쇼핑인사이트를 서버가 더 받아 붙인 뒤 재료를 만든다(add_fetched)."""
    if not isinstance(payload, dict) or not payload.get("v3"):
        return payload
    out = dict(payload)
    out.pop("inputs", None)
    inputs = clean_inputs(payload.get("inputs"))
    if inputs:
        out["inputs"] = inputs  # 제안서 화면이 월 매출·월 광고비 칸을 미리 채운다(직원이 고칠 수 있음)
    try:
        add_fetched(out, fetch)
    except Exception as e:  # 더 받기가 통째로 실패해도 원래 자료로 만든다
        logger.warning(f"[제안서v3] 추가 자료 받기 생략: {type(e).__name__}")
    try:
        facts = proposal_facts.build(out, now=now)
    except Exception as e:  # 재료를 못 만들면 문장도 못 만든다 — 원본만 보관
        logger.warning(f"[제안서v3] 재료 정리 실패: {e}")
        out["v3Error"] = "facts"
        return out
    out["facts"] = facts
    try:
        key = api_key if api_key is not None else os.getenv("ANTHROPIC_API_KEY", "")
        res = proposal_copy.generate(facts, api_key=key or None, client=client)
        out["copy"] = res.get("copy") or {}
        out["copyMeta"] = {"source": res.get("source") or {}, "aiProblems": res.get("aiProblems") or [], "wording": COPY_WORDING}
    except Exception as e:
        logger.warning(f"[제안서v3] 문장 생성 실패 — 규칙 문장으로: {e}")
        out["copy"] = proposal_copy.template(facts)
        out["copyMeta"] = {"source": {"template": True}, "aiProblems": ["generate-failed"], "wording": COPY_WORDING}
    return out
