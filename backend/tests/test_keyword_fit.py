"""회귀 — 키워드 적합도 판정 (2026-11-16 · 초콜릿 판매자 제안서 사고)

지키는 것:
  ① 판정기 — 부록 B(로컬 제안서 생성기 시험)를 그대로: 수식어·단위 제거 · 노이즈 · 핵심 명사 포함 ·
     시즌 창 · 다른 형태 상품 · 타사 브랜드 · 정보 탐색어.
  ② 사유 코드 — 탈락마다 정해진 8개 코드 중 하나.
  ③ 제안서 재료(proposal_facts.build) — 초콜릿 판매자 사례에서 빼빼로 계열이 targets·groups·상품명 처방·golden 어디에도 없다.
     생초콜릿·수제초콜릿이 통과한다. 탈락 목록과 사유가 묶음에 남는다.
  ④ 닭발 — 정보 탐색어 '닭발레시피'는 공략 아님(groups 정보/방식으로), 타사 '예시네정과' 의 '예시네무뼈닭발' 탈락.
  ⑤ 문장(proposal_copy) — 규칙 문장에 탈락 키워드가 없다 · 인기어를 「상품명에 넣을 말」로 처방하지 않는다 ·
     AI 문장이 탈락 키워드·지난 시즌을 말하면 그 칸을 버린다 · 프롬프트에 생성일과 규칙이 들어간다.

⚠️ 수능 — 2026년(2027학년도) 수능은 11/19 다. 지시서는 11/13 을 「당일」로 봤지만 실제 달력 기준으로
   11/13 은 6일 전이라 시즌 창(2~75일, 대표 확정 「지시서 그대로 2일」) 안이다 ⇒ 수능초콜릿은 **통과**가 맞다.
"""
import json
import os
import re
import sys
from datetime import date, datetime

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.abspath(os.path.join(HERE, "..")))

import keyword_fit as kf          # noqa: E402
import proposal_copy as pc        # noqa: E402
import proposal_facts as pf       # noqa: E402

passed = failed = 0


def ok(cond, msg):
    global passed, failed
    if cond:
        passed += 1
    else:
        failed += 1
        print("  ✗", msg)


TODAY = date(2026, 11, 13)


def keywords_of(gate, rows):
    """부록 B 의 build_keywords 대신 — 통과(정보 탐색어 제외) 검색량순 6개."""
    p, _ = gate.split(rows)
    p = [r for r in p if not r.get("infoIntent")]
    p.sort(key=lambda r: -(r.get("total") or 0))
    return [r["keyword"] for r in p][:6]


# ───────────── ① 부록 B — 판정기 ─────────────

# 수식어·단위
anc = kf.anchors({"name": "제주 구좌당근 햇당근 흙 주스용 산지직송 5kg 10kg", "tags": ["당근즙"], "categoryLeaf": "당근"}, "당근")
ok(not kf.is_relevant("쌀20KG", anc), "'0kg' 글자 겹침으로 통과하던 사고")
ok(not kf.is_relevant("당근마켓", anc), "노이즈")
ok(kf.is_relevant("당근주스", anc), "당근주스 관련")
ok(kf.is_relevant("구좌당근", anc), "구좌당근 관련")
ok(not kf.is_relevant("수제선물세트", anc), "수식어만 남으면 무관")

# 시즌 창
ok(not kf.season_ok("빼빼로데이 선물", date(2026, 11, 13)), "빼빼로데이 11/13 지남")
ok(kf.season_ok("빼빼로데이 선물", date(2026, 10, 20)), "빼빼로데이 10/20 22일 전")
ok(kf.season_ok("크리스마스 초콜릿", date(2026, 11, 13)), "크리스마스 42일 전")
ok(not kf.season_ok("발렌타인 초콜릿", date(2026, 11, 13)), "발렌타인 93일 전 — 너무 멂")
ok(kf.season_ok("발렌타인 초콜릿", date(2026, 1, 20)), "발렌타인 1/20 통과")
ok(kf.season_ok("수제초콜릿", date(2026, 11, 13)), "시즌어 아님")
ok(kf.season_ok("수능초콜릿", date(2026, 11, 13)), "수능 11/19 — 6일 전 통과(실제 달력)")
ok(not kf.season_ok("수능초콜릿", date(2026, 11, 18)), "수능 전날 — 늦음")
ok(not kf.season_ok("수능초콜릿", date(2026, 11, 19)), "수능 당일 — 늦음")
ok(not kf.season_ok("수능초콜릿", date(2026, 11, 20)), "수능 지남")
ok(kf.season_ok("수능선물", date(2025, 11, 1)) and not kf.season_ok("수능선물", date(2025, 11, 13)), "2025 수능 11/13")
ok(kf.days_until("설선물", date(2026, 11, 16)) == 83 and not kf.season_ok("설선물", date(2026, 11, 16)), "2027 설 2/7 — 11/16 기준 83일")
ok(kf.season_ok("설선물", date(2026, 11, 24)), "2027 설 — 11/24 부터 75일 안")
ok(kf.season_ok("추석선물세트", date(2026, 9, 1)) and not kf.season_ok("추석선물세트", date(2026, 9, 26)), "2026 추석 9/25")

# 핵심 명사(검색광고 연관어 닮은꼴)
bagel = {"name": "1달러 베이글 수제 화덕 당일생산", "categoryLeaf": "식빵/베이글",
         "tags": ["아침대용", "코스트코베이글", "수제베이글", "저당베이글", "베이글토스트", "아침식사메뉴"]}
ok(kf.core_anchors(bagel, "베이글") == ["베이글"], "베이글 핵심 명사")
rows = [{"keyword": k, "total": v} for k, v in [("코스트코", 983400), ("침대", 110100), ("프렌치토스트", 34230), ("저당밥솥", 20770),
                                               ("아침메뉴추천", 16600), ("수제베이글", 3000), ("플레인베이글", 2500), ("베이글 맛집", 9000)]]
names = keywords_of(kf.Gate(bagel, "베이글", TODAY), rows)
ok(names == ["수제베이글", "플레인베이글"], f"베이글 공략 = 수제·플레인 (맛집은 정보탐색어): {names}")

carrot = {"name": "제주 구좌당근 햇당근 흙 주스용 산지직송 5kg 10kg", "categoryLeaf": "당근", "tags": ["제주당근", "당근주스"]}
cores, anc = kf.core_anchors(carrot, "당근"), kf.anchors(carrot, "당근")
ok(not kf.is_relevant("제주공항", anc, cores) and not kf.is_relevant("제주호텔", anc, cores), "제주공항·호텔 탈락")
ok(kf.is_relevant("당근주스", anc, cores) and kf.is_relevant("흙당근", anc, cores), "당근주스·흙당근 통과")

fish = {"name": "동해안 당일조업 제철 알도루묵 알배기도루묵", "categoryLeaf": "기타생선", "tags": ["도루묵구이", "도루묵찌개"]}
cores, anc = kf.core_anchors(fish, "도루묵"), kf.anchors(fish, "도루묵")
ok(not kf.is_relevant("조개구이", anc, cores) and not kf.is_relevant("메로구이", anc, cores), "조개구이·메로구이 탈락")
ok(kf.is_relevant("알도루묵", anc, cores) and kf.is_relevant("도루묵 제철", anc, cores), "알도루묵·도루묵 제철 통과")

choc = {"name": "프리미엄 생초콜릿 수제초콜릿 파베초콜릿", "categoryLeaf": "초콜릿", "tags": ["다크초콜릿", "발렌타인데이"]}
ok("초콜릿" in kf.core_anchors(choc, "파베초콜릿"), "초콜릿 핵심 명사")

chicken = {"name": "직화 무뼈 닭발 매운 뼈없는 숯불 닭발 국내산 200g", "categoryLeaf": "닭양념육", "tags": ["닭발", "숯불닭발"]}
cores, anc = kf.core_anchors(chicken, "무뼈닭발"), kf.anchors(chicken, "무뼈닭발")
ok("닭발" in cores, "닭발 핵심 명사")
ok(not kf.is_relevant("숯불", anc, cores) and kf.is_relevant("튤립닭발", anc, cores), "숯불 탈락·튤립닭발 통과")

# 다른 형태 상품
prod = {"name": "대추방울토마토 산지직송 GAP 로얄과 2kg", "category": "식품>농산물>채소>토마토", "tags": ["방울토마토"]}
ok(kf.is_other_form("토마토마리네이드", prod) and kf.is_other_form("토마토주스", prod) and kf.is_other_form("토마토요리", prod),
   "토마토 마리네이드·주스·요리 = 다른 형태")
ok(not kf.is_other_form("방울토마토", prod) and not kf.is_other_form("스테비아방울토마토", prod), "방울토마토 = 같은 형태")
ok(not kf.is_other_form("토마토주스", {"name": "착즙 토마토주스 1L", "category": "식품>음료"}), "주스 파는 집엔 주스가 맞음")
ok(not kf.is_other_form("녹차", {"name": "제주 녹차 잎차"}), "녹차 — 짧은 말은 안 자름")

# 다른 형태 — 같은 상품을 부르는 말은 떨어뜨리지 않는다(2026-11-21 · 교차검증 지적: 베이글 상품의 '베이글빵' 오탐)
bagel2 = {"name": "플레인 베이글", "category": "식품>과자/베이커리>베이글", "categoryLeaf": "베이글", "tags": []}
gb2 = kf.Gate(bagel2, "베이글", TODAY)
ok(gb2.reason("베이글빵") is None and gb2.reason("수제베이글빵") is None, "베이글빵 — 끝 분류가 '베이글'(빵의 한 종류)이라 같은 상품")
ok(kf.Gate({"name": "플레인 베이글", "category": "식품>과자/베이커리>베이글", "tags": []}, "베이글", TODAY).reason("베이글빵") is None,
   "끝 분류 칸이 없어도 카테고리 경로의 마지막 조각을 끝 분류로 본다")
ok(kf.Gate(bagel, "베이글", TODAY).reason("베이글빵") is None, "끝 분류가 '식빵/베이글' 인 베이글 상품의 베이글빵")
ok(kf.Gate({"name": "착즙 100% 제주 감귤 1L", "categoryLeaf": "과일주스"}, "감귤", TODAY).reason("감귤주스") is None,
   "카테고리 끝 분류에 그 형태가 있으면 같은 형태(상품명·태그에 '주스'가 없어도)")
ok(kf.Gate({"name": "제주 감귤 5kg", "categoryLeaf": "감귤"}, "감귤", TODAY).reason("감귤주스") == "other_form", "과일 파는 집의 감귤주스는 다른 형태")
ok(kf.Gate({"name": "유기농 캐모마일 티백 50개입", "category": "식품>음료>차류>허브차"}, "캐모마일", TODAY).reason("캐모마일차") is None,
   "캐모마일차 — 차류 카테고리 상품의 '차'는 같은 형태")
ok(not kf.is_other_form("토마토쥬스", {"name": "착즙 토마토주스 1L", "category": "식품>음료"}), "같은 형태의 다른 표기(주스·쥬스)")
ok(not kf.is_other_form("토마토케찹", {"name": "유기농 토마토케첩"}), "같은 형태의 다른 표기(케첩·케찹)")
# 재료에서 만든 다른 상품은 그대로 탈락한다(보강이 문을 넓히지 않는다)
sweet = {"name": "해남 꿀고구마 3kg", "category": "식품>농산물>채소>고구마", "categoryLeaf": "고구마"}
gs = kf.Gate(sweet, "고구마", TODAY)
ok(gs.reason("고구마빵") == "other_form" and gs.reason("고구마칩") == "other_form" and gs.reason("고구마라떼") == "other_form",
   "고구마 → 고구마빵·칩·라떼 = 다른 형태")
ok(kf.Gate({"name": "플레인 베이글"}, "베이글", TODAY).reason("베이글빵") == "other_form", "끝 분류가 없으면 근거가 없어 종전처럼 탈락(알려진 한계)")
# ⛔ 메인 키워드가 종류 이름 사전에 있다는 것은 근거가 아니다 — 맛·재료 이름일 수 있다(2026-11-22 교차검증 재현 2건)
ok(kf.Gate({"name": "얼그레이 쿠키", "category": "식품>과자/베이커리>쿠키/비스킷", "categoryLeaf": "쿠키/비스킷", "tags": []}, "얼그레이", TODAY)
   .reason("얼그레이차") == "other_form", "얼그레이 쿠키의 '얼그레이차' 는 다른 형태(끝 분류가 쿠키/비스킷)")
ok(kf.Gate({"name": "인절미 스낵", "category": "식품>과자/베이커리>스낵", "categoryLeaf": "스낵", "tags": []}, "인절미", TODAY)
   .reason("인절미떡") == "other_form", "인절미 스낵의 '인절미떡' 은 다른 형태(끝 분류가 스낵)")
ok(kf.Gate({"name": "베이글칩 오리지널", "categoryLeaf": "베이글칩"}, "베이글", TODAY).reason("베이글빵") == "other_form",
   "끝 분류가 종류 이름을 품기만 한 다른 말이면 근거가 아니다(정확히 같아야 한다)")
# ⛔ 카테고리 윗단계('과자/베이커리')는 근거가 아니다 — 초콜릿도 그 밑에 있다(2026-11-22 교차검증 재현: '파베초콜릿빵' 이 새로 통과했다)
gcb = kf.Gate({"name": "생초콜릿 파베초콜릿", "category": "식품>과자/베이커리>초콜릿", "categoryLeaf": "초콜릿", "tags": []}, "파베초콜릿", TODAY)
ok(gcb.reason("파베초콜릿빵") == "other_form", "베이커리 카테고리의 초콜릿 상품 — '파베초콜릿빵' 은 다른 형태")
ok(gcb.reason("초콜릿빵") == "other_form", "메인 키워드를 통째로 품지 않은 '초콜릿빵' 도 다른 형태")
ok(kf.Gate({"name": "수제 초콜릿", "category": "식품>과자/베이커리>초콜릿", "categoryLeaf": "초콜릿"}, "초콜릿", TODAY)
   .reason("초콜릿빵") == "other_form", "메인 키워드가 '초콜릿'이어도 '초콜릿빵' 은 다른 형태(초콜릿은 빵의 종류가 아니다)")
ok(kf.Gate({"name": "통밀 베이글", "categoryLeaf": "베이글"}, "통밀베이글", TODAY).reason("베이글빵") == "other_form",
   "메인 키워드를 통째로 품지 않으면 종류가 맞아도 다른 형태로 둔다(알려진 한계)")
ok(kf.Gate({"name": "통밀 베이글", "categoryLeaf": "베이글"}, "통밀베이글", TODAY).reason("통밀베이글빵") is None, "메인 키워드를 통째로 품으면 통과")
ok(kf.Gate({"name": "수제 휘낭시에"}, "휘낭시에", TODAY).reason("휘낭시에빵") == "other_form", "사전에 없는 종류는 종전처럼 탈락(알려진 한계)")
ok(kf.is_other_form("베이글빵", bagel2) and not kf.is_other_form("베이글빵", bagel2, "베이글"), "종류 이름 꼬리 판정은 메인 키워드를 알 때만")
ok(kf.is_other_form("베이글주스", bagel2, "베이글") and kf.is_other_form("베이글떡", bagel2, "베이글"), "빵의 종류는 '빵' 꼬리에만 통한다")
ok(kf.Gate({"name": "콩고물 인절미 1kg", "categoryLeaf": "인절미"}, "인절미", TODAY).reason("인절미떡") is None, "인절미떡 — 끝 분류가 '인절미'(떡의 한 종류)")

# 타사 브랜드
toks = kf.competitor_brand_tokens(["예시네정과", "우리닭발", "수제", "밀크"], chicken, "무뼈닭발")
ok("예시네" in toks, "예시네정과 → 예시네")
ok("수제" not in toks, "범용 수식어는 브랜드로 안 봄")
ok(kf.competitor_brand_tokens(["밀크"], choc, "파베초콜릿") == ["밀크"], "핵심 명사와 무관한 브랜드는 남김")
ok(kf.competitor_brand_tokens(["초콜릿"], {"name": "x"}, "파베초콜릿") == [], "핵심 명사 안에 든 말은 브랜드 아님")

# ───────────── ② 사유 코드 ─────────────
g = kf.Gate({"name": "프리미엄 생초콜릿 수제초콜릿 파베초콜릿", "category": "식품>젤리/사탕/초콜릿>초콜릿",
             "categoryLeaf": "초콜릿"}, "파베초콜릿", TODAY, competitor_names=["달콤하우스"])
ok(g.reason("수제선물세트") == "modifier_only", "사유 modifier_only")
ok(g.reason("빼빼로") == "no_core", "사유 no_core — 빼빼로")
ok(g.reason("빼빼로데이초콜릿") == "season_passed", "사유 season_passed")
ok(g.reason("달콤하우스초콜릿") == "competitor_brand", "사유 competitor_brand")
ok(g.reason("초콜릿케이크빵") == "other_form", "사유 other_form")
ok(g.reason("초콜릿당근마켓") == "noise", "사유 noise")
p, x = g.split([{"keyword": "초콜릿만들기", "total": 10}, {"keyword": "파베초콜릿", "total": 9}])
ok(p and p[0].get("infoIntent") and not x, "정보 탐색어 = 통과 + infoIntent 표시")
ok(not any(r["keyword"] == "파베초콜릿" for r in p + x), "메인 키워드 자신은 어느 쪽에도 없음")
ok(set(kf.REASONS) == {"modifier_only", "no_core", "low_overlap", "noise", "season_passed", "competitor_brand",
                       "other_form", "other_variety", "info_intent"}, "사유 코드 9개(판본 2: other_variety 가산)")
# 영업 담당 화면 「뺀 이유」 칸에 그대로 보이는 말 — 문법 용어 · 개발 말투를 쓰지 않는다(2026-12-16 쉬운 말 · 「알아보는 말」은 개발 이력 글과 같은 말)
_HARD = ("수식어", "명사", "타사", "정보 탐색어", "무관한", "부족", "판정")
ok(not [v for v in kf.REASONS.values() if any(h in v for h in _HARD)] and kf.REASONS["info_intent"].startswith("알아보는 말"),
   "뺀 이유 이름표는 쉬운 말: %s" % [v for v in kf.REASONS.values() if any(h in v for h in _HARD)])

# 같은 종류의 다른 상품(판본 2) — 짧은 핵심 명사만 공유하고 붙은 말이 상품 쪽에 없으면 탈락
ok(g.reason("화이트초콜릿") == "other_variety", "화이트초콜릿 = 같은 종류의 다른 상품")
ok(g.reason("말차생초콜릿") == "other_variety", "말차생초콜릿 = 다른 맛")
ok(g.reason("생초콜릿") is None and g.reason("수제초콜릿") is None, "붙은 말이 상품명에 있으면 통과(생·수제)")
ok(g.reason("수능초콜릿") is None, "시즌어는 떼고 본다")
ok(g.reason("초콜릿선물") is None and g.reason("파베초콜릿선물") is None, "범용 수식어·메인 키워드 포함은 통과")
gt = kf.Gate({"name": "프리미엄 생초콜릿 수제초콜릿 파베초콜릿", "tags": ["화이트초콜릿"]}, "파베초콜릿", TODAY)
ok(gt.reason("화이트초콜릿") is None, "판매자 태그에 있으면 통과 — 블랙리스트 아님")
gb = kf.Gate(bagel, "베이글", TODAY)
ok(gb.reason("플레인베이글") is None, "메인 키워드를 품은 말은 이 판정을 받지 않음(부록 B 플레인베이글)")
gd = kf.Gate(chicken, "무뼈닭발", TODAY)
ok(gd.reason("국물닭발") == "other_variety" and gd.reason("튤립닭발") == "other_variety", "닭발 — 국물·튤립 = 다른 상품")
ok(gd.reason("숯불닭발") is None and gd.reason("매운닭발") is None, "닭발 — 숯불(상품명)·매운(수식어) 통과")
ok(gd.reason("무뼈족발") in ("no_core", "low_overlap", "other_variety"), "무뼈족발 탈락")

# 상품명 처방 — 시즌어·정보 탐색어는 넣지 않는다
ok(not kf.name_worthy("수능초콜릿") and not kf.name_worthy("파베초콜릿만들기") and kf.name_worthy("수제초콜릿"),
   "name_worthy — 시즌어·정보 탐색어 제외")
ok(g.describe()["date"] == "2026-11-13" and g.describe()["version"] == kf.GATE_VERSION, "판정 정보")

# ───────────── ③ 초콜릿 판매자 사례 — 제안서 재료 ─────────────

def rk(k, total, pc=None, mo=None, comp="중간"):
    return {"keyword": k, "monthlyPcQcCnt": pc, "monthlyMobileQcCnt": mo, "totalVolume": total, "compIdx": comp}


CHOCO = {
    "v3": True, "keyword": "파베초콜릿", "name": "예시초콜릿",
    "storeUrl": "https://smartstore.naver.com/example/products/123",
    "productName": "프리미엄 생초콜릿 수제초콜릿 파베초콜릿",
    "volume": [{"relKeyword": "파베초콜릿", "monthlyPcQcCnt": 1310, "monthlyMobileQcCnt": 8200, "compIdx": "중간"}],
    "related": {
        "related_keywords": [rk("빼빼로", 387900, 58300, 329600), rk("수제빼빼로", 41160, 5360, 35800),
                             rk("빼빼로만들기", 88300), rk("수능초콜릿", 20670, 4670, 16000), rk("동결건조딸기", 9910, 1660, 8250),
                             rk("화이트초콜릿", 9060), rk("빼빼로데이", 235700), rk("빼빼로선물", 23340),
                             rk("발렌타인데이", 31310), rk("화이트데이", 26240), rk("파베초콜릿만들기", 3000)],
        "golden_keywords": [rk("수제초콜릿", 8860, 3100, 5760, "낮음") | {"isGolden": True},
                            rk("생초콜릿", 7200, None, None, "") | {"isGolden": True}],
        "total_found": 400,
    },
    "advertiser": {"product_info": {"product_name": "프리미엄 생초콜릿 수제초콜릿 파베초콜릿", "price": 18500},
                   "competitor_comparison": {"items": [{"store_name": "로이스몰", "brand": "로이스", "price": 30000}]}},
    "htmlDetail": {"reviewData": {"category": "식품>젤리/사탕/초콜릿>초콜릿", "reviewCount": 63, "rating": 4.9},
                   "sellerTags": ["다크초콜릿", "밀크초콜릿", "수제초콜릿선물", "초콜릿선물", "초콜릿포장", "발렌타인데이",
                                  "결혼기념일선물", "여자친구선물"]},
    "datalab": {"categoryKeywords": {
        "popular": [{"keyword": "빼빼로데이", "volume": 235700}, {"keyword": "초콜릿", "volume": 120000},
                    {"keyword": "빼빼로", "volume": 387900}, {"keyword": "빼빼로만들기", "volume": 88300},
                    {"keyword": "초콜릿선물", "volume": 30000}],
        "rising": [{"keyword": "빼빼로데이", "volume": 235700, "growth": 1661.1}]}},
}
NOW = datetime(2026, 11, 13, 10, 0, tzinfo=pf.KST)
f = pf.build(CHOCO, now=NOW)
kw = f["keywords"]
tg = [t["keyword"] for t in kw["targets"]]
for bad in ("빼빼로", "수제빼빼로", "빼빼로만들기", "동결건조딸기", "빼빼로데이", "빼빼로선물"):
    ok(bad not in tg, f"공략 키워드에 {bad} 없음")
ok("수제초콜릿" in tg and "생초콜릿" in tg, f"수제초콜릿·생초콜릿 통과: {tg}")
ok("수능초콜릿" in tg, "수능초콜릿 — 실제 수능(11/19) 6일 전이라 통과")
ok("파베초콜릿만들기" not in tg, "정보 탐색어는 공략 아님")
vols = {r["keyword"]: r["total"] for r in kw["targets"]}
ok(tg == sorted(tg, key=lambda k: -vols[k]), "검색량순")
ok(tg.index("수제초콜릿") < tg.index("생초콜릿"), "수제초콜릿(8,860) → 생초콜릿(7,200)")
ok("생초콜릿" not in kw["targetsMissingInName"], "상품명에 이미 있는 생초콜릿은 처방 안 함")
ok("수능초콜릿" not in kw["targetsMissingInName"], "시즌어는 상품명 처방 안 함(공략에는 남음)")
ok("화이트초콜릿" not in tg, "화이트초콜릿 공략 아님")
ok(not any("빼빼로" in m for m in kw["targetsMissingInName"]), "상품명 처방에 빼빼로 없음")
allg = [x["keyword"] for grp in kw["groups"].values() for x in grp]
ok(not any("빼빼로" in w for w in allg), f"groups 어디에도 빼빼로 없음: {allg}")
ok(not any("빼빼로" in w["keyword"] for w in kw["golden"]), "golden 에 빼빼로 없음")
ok(not any("빼빼로" in w["keyword"] for w in kw["rows"]), "rows(표)에 빼빼로 없음")
ok("파베초콜릿만들기" in [x["keyword"] for x in kw["groups"]["info"]], "정보 탐색어는 groups.info 로")
ex = {x["keyword"]: x["reason"] for x in kw["excluded"]}
ok(ex.get("빼빼로") == "no_core" and ex.get("수제빼빼로") == "no_core" and ex.get("동결건조딸기") == "no_core", f"탈락 사유: {ex}")
ok(ex.get("발렌타인데이") == "no_core", "발렌타인데이 — 핵심 명사 없음(판정은 관련도부터)")
ok(ex.get("파베초콜릿만들기") == "info_intent", "정보 탐색어는 사유 info_intent 로도 남김(공략 제외)")
ok(ex.get("화이트초콜릿") == "other_variety", "화이트초콜릿 사유 = 같은 종류의 다른 상품")
ok(kw["gate"]["date"] == "2026-11-13" and kw["gate"]["hasTags"] is True, "판정 정보 저장")
ok(f["product"].get("tags", [])[:2] == ["다크초콜릿", "밀크초콜릿"], "판매자 태그를 product 에 실음")
ok(f["version"] >= 2, "사실값 판본 올림")
pop = {p["keyword"]: p["fit"] for p in f["datalab"]["categoryPopular"]}
ok(pop.get("빼빼로데이") is False and pop.get("빼빼로") is False and pop.get("초콜릿선물") is True, f"인기어 적합 표시: {pop}")
ok(f["datalab"]["rising"][0]["fit"] is False, "급상승어 빼빼로데이 = 부적합")
json.dumps(f, ensure_ascii=False)

# 같은 상품, 날짜만 바꾸면 시즌어가 따라 움직인다
f2 = pf.build(CHOCO, now=datetime(2026, 10, 20, tzinfo=pf.KST))
ok("빼빼로데이" in {x["keyword"]: 1 for x in f2["keywords"]["excluded"]}, "빼빼로데이 — 10/20 에도 핵심 명사 없음으로 탈락")
f3 = pf.build(CHOCO, now=datetime(2026, 11, 19, tzinfo=pf.KST))
ok("수능초콜릿" not in [t["keyword"] for t in f3["keywords"]["targets"]], "수능 당일 생성 — 수능초콜릿 탈락")

# 경쟁 「높음」으로 확인된 것만 뺀다(미확인은 둔다) — 대표 확정 2026-11-16
b = json.loads(json.dumps(CHOCO))
b["related"]["related_keywords"].append(rk("다크초콜릿", 50000, comp="높음"))
f4 = pf.build(b, now=NOW)
ok("다크초콜릿" not in [t["keyword"] for t in f4["keywords"]["targets"]], "경쟁 높음 제외")
ok("생초콜릿" in [t["keyword"] for t in f4["keywords"]["targets"]], "경쟁 미확인(생초콜릿)은 남김")

# 적합 키워드가 하나도 없으면 비워 둔다(엉뚱한 말로 채우지 않는다)
b = json.loads(json.dumps(CHOCO))
b["related"] = {"related_keywords": [rk("빼빼로", 387900), rk("동결건조딸기", 9910)], "golden_keywords": []}
f5 = pf.build(b, now=NOW)
ok(f5["keywords"]["targets"] == [] and f5["keywords"]["targetsMissingInName"] == [], "적합 없으면 targets 비움")
ok(all(not v for v in f5["keywords"]["groups"].values()), "groups 도 비움")

# pool(검색량 상위 300) — 상위 50 밖의 관련 키워드도 판정 대상
b = json.loads(json.dumps(CHOCO))
b["related"]["pool"] = [rk("말차생초콜릿", 1500), rk("밀크초콜릿", 1400)]
f6 = pf.build(b, now=NOW)
ok("밀크초콜릿" in [t["keyword"] for t in f6["keywords"]["targets"]] or
   "밀크초콜릿" in [x["keyword"] for g_ in f6["keywords"]["groups"].values() for x in g_], "pool 의 관련 키워드도 쓴다(판매자 태그 밀크초콜릿)")
ok({x["keyword"]: x["reason"] for x in f6["keywords"]["excluded"]}.get("말차생초콜릿") == "other_variety", "pool 의 다른 맛은 탈락")

# ───────────── ④ 닭발 — 정보 탐색어 · 타사 브랜드 ─────────────
DAKBAL = {
    "v3": True, "keyword": "무뼈닭발", "name": "테스트닭발",
    "productName": "직화 무뼈 닭발 매운 뼈없는 숯불 닭발 국내산 200g",
    "related": {"related_keywords": [rk("닭발레시피", 30000), rk("예시네무뼈닭발", 12000), rk("숯불닭발", 9000),
                                     rk("국물닭발", 7000), rk("무뼈닭발맛집", 5000), rk("숯불", 80000), rk("튤립닭발", 3000)],
                "golden_keywords": []},
    "advertiser": {"product_info": {"product_name": "직화 무뼈 닭발 매운 뼈없는 숯불 닭발 국내산 200g", "category1": "식품",
                                    "category2": "축산", "category3": "닭고기", "category4": "닭양념육"},
                   "competitor_comparison": {"items": [{"store_name": "예시네정과", "brand": ""},
                                                        {"store_name": "닭발명가", "brand": "닭발명가"}]}},
    "htmlDetail": {"sellerTags": ["닭발", "숯불닭발"]},
}
fd = pf.build(DAKBAL, now=NOW)
names = [t["keyword"] for t in fd["keywords"]["targets"]]
ok("닭발레시피" not in names and "예시네무뼈닭발" not in names, f"닭발 공략: {names}")
ok(any("닭발" in n for n in names), "닭발 계열 공략 키워드 있음")
non_buy = [x["keyword"] for grp in ("method", "info") for x in fd["keywords"]["groups"][grp]]
ok("닭발레시피" in non_buy, f"닭발레시피는 방식/정보 그룹으로: {non_buy}")
ok({x["keyword"]: x["reason"] for x in fd["keywords"]["excluded"]}.get("예시네무뼈닭발") == "competitor_brand", "예시네 = 타사 브랜드")
ok("숯불" not in names, "숯불 단독 탈락")

# ───────────── ⑤ 문장 ─────────────
c = pc.template(f)
txt = json.dumps(c, ensure_ascii=False)
ok("빼빼로" not in txt, "규칙 문장에 빼빼로 없음")
ok("상품명 앞부분과 광고 키워드에 넣으면" not in c["market.killer"], "인기어를 상품명 처방으로 쓰지 않음")
ok("'초콜릿선물'" in c["market.killer"] or "'초콜릿'" in c["market.killer"], f"적합한 인기어만 언급: {c['market.killer'][:80]}")
good, bad = pc.validate(c, f)
ok(not bad, f"규칙 문장은 스스로 검사 통과: {bad[:3]}")
ai = {"summary.problem": "고객이 많이 찾는 '빼빼로'가 상품명에 없어 수요를 놓치고 있습니다.",
      "timing.killer": "다가오는 어버이날 시즌을 앞두고 미리 준비해야 합니다.",
      "diag.opportunity": "같은 상품으로 '수제초콜릿'·'생초콜릿'을 공략할 수 있습니다.",
      "voc.hook1.t": "\"어버이날 선물로 샀어요\"",
      "voc.hook2.t": "\"빼빼로보다 맛있어요\""}
good, bad = pc.validate(ai, f)
why = dict(bad)
ok("summary.problem" not in good and "탈락 키워드" in why.get("summary.problem", ""), f"탈락 키워드 언급 칸 버림: {why}")
ok("timing.killer" not in good and "시즌" in why.get("timing.killer", ""), "지난·먼 시즌을 다가온다고 쓰면 버림")
ok("diag.opportunity" in good, "공략 키워드만 언급한 칸은 통과")
ok("voc.hook1.t" in good, "리뷰 인용 칸(voc)은 시즌 검사에서 뺀다")
ok("voc.hook2.t" not in good, "리뷰 인용 칸이라도 탈락 키워드는 버림")
ok("387" not in "".join(sorted(pc._allowed_numbers(f))) or "387900" not in pc._allowed_numbers(f), "탈락 키워드 검색량은 허용 숫자 아님")
pr = pc.prompt(f, c)
ok("2026-11-13" in pr and "facts.keywords.targets" in pr, "프롬프트에 생성일·공략 키워드 규칙")
ok("빼빼로" not in pr, "프롬프트 사실값에도 탈락 키워드 없음")

# 탈락어가 표시 한도(60개)보다 많아도 문장 검사는 전부 본다(2026-11-21 · 교차검증 지적: 61번째 이후 탈락어가 AI 문장 검사를 빠져나감)
b = json.loads(json.dumps(CHOCO))
b["related"]["pool"] = [rk(f"빼빼로맛{i:03d}", 300000 - i) for i in range(70)]
f7 = pf.build(b, now=NOW)
k7 = f7["keywords"]
ok(len(k7["excluded"]) == pf.EXCLUDED_SHOWN and k7["excludedTotal"] >= 78, f"표시 목록은 한도까지 · 전체 개수는 따로: {len(k7['excluded'])}/{k7.get('excludedTotal')}")
ok("화이트초콜릿" not in [x["keyword"] for x in k7["excluded"]], "화이트초콜릿은 표시 목록(검색량 상위 60) 밖")
ok("화이트초콜릿" in k7["banned"] and "빼빼로맛069" in k7["banned"], "문장 검사용 목록에는 탈락어가 전부 있다")
ok("파베초콜릿만들기" not in k7["banned"], "정보 탐색어는 금지어가 아니다(정보 그룹에 쓴다)")
ai7 = {"summary.problem": "상품명 앞쪽에 '화이트초콜릿'을 넣어 수요를 받으세요.",
       "diag.opportunity": "같은 상품으로 '수제초콜릿'·'생초콜릿'을 공략할 수 있습니다."}
good, bad = pc.validate(ai7, f7)
ok("summary.problem" not in good and "탈락 키워드" in dict(bad).get("summary.problem", ""), f"표시 한도 밖 탈락어를 권하는 문장도 버림: {bad}")
ok("diag.opportunity" in good, "공략 키워드만 언급한 칸은 그대로 통과")
sf7 = pc.safe_facts(f7)["keywords"]
ok("banned" not in sf7 and "excluded" not in sf7 and "excludedTotal" not in sf7, "AI 에 보여 주는 사실값에는 탈락 목록이 없다")
ok("화이트초콜릿" not in pc.prompt(f7, pc.template(f7)) and "빼빼로맛" not in pc.prompt(f7, pc.template(f7)), "프롬프트에도 탈락어 없음")
ok(not pc.validate(pc.template(f7), f7)[1], "규칙 문장은 스스로 검사 통과(탈락어가 많아도)")
old7 = json.loads(json.dumps(f)); old7["keywords"].pop("banned", None)
ok("summary.problem" not in pc.validate(ai, old7)[0], "banned 칸이 없는 묶음은 종전처럼 excluded 로 검사")
src_pf = open(os.path.join(HERE, "..", "proposal_facts.py"), encoding="utf-8").read()
ok('"banned": banned_keys(excluded)' in src_pf, "묶음에 문장 검사용 전체 목록을 싣는다")

# 공략 키워드가 없을 때 문장이 어색하지 않다
c5 = pc.template(f5)
ok("빼빼로" not in json.dumps(c5, ensure_ascii=False), "적합 없음 — 문장에 빼빼로 없음")
ok(c5["targets.killer"] and "''" not in json.dumps(c5, ensure_ascii=False), "빈 따옴표 없음")

# main.py — 연관어 pool · /api/keywords/fit 배선(소스 검사, fastapi 없음)
src_main = open(os.path.join(HERE, "..", "main.py"), encoding="utf-8").read()
i = src_main.find('@app.post("/api/keywords/related")')
ok('"pool"' in src_main[i:i + 7000], "연관어 응답에 pool 가산")
ok('@app.post("/api/keywords/fit")' in src_main and "keyword_fit" in src_main, "/api/keywords/fit 경로")
ok('"excludedTotal": len(excluded)' in src_main, "판정 API 가 탈락 전체 개수를 준다")
src_cr = open(os.path.join(HERE, "..", "naver_crawler.py"), encoding="utf-8").read()
ok('"sellerTags"' in src_cr and "def extract_seller_tags" in src_cr, "상세 진단에 판매자 태그 추출")
ok(kf.GATE_VERSION >= 4, "판정 판본")

# ───────────── 메인 키워드를 품었어도 다른 상품 (2026-12-14 영업팀 요청 · 한우곰탕 판매자에 '닭곰탕') ─────────────
D14 = date(2026, 12, 14)
gg = kf.Gate({"name": "", "store": "예시한우곰탕", "category": "식품 > 냉동/간편조리식품 > 국/탕/찌개",
              "categoryLeaf": "국/탕/찌개"}, "곰탕", today=D14)
ok(gg.reason("닭곰탕") == "other_variety", "한우곰탕 집의 닭곰탕 = 주재료가 다른 상품")
ok(gg.reason("돼지곰탕") == "other_variety", "한우곰탕 집의 돼지곰탕 = 주재료가 다른 상품")
ok(gg.reason("한우곰탕") is None, "상품 쪽에 있는 주재료는 통과")
ok(gg.reason("사골곰탕") is None and gg.reason("꼬리곰탕") is None, "부위 이름(사골·꼬리)은 주재료 판정 대상이 아니다")
ok(gg.reason("냉동곰탕") is None and gg.reason("수제곰탕") is None, "수식어만 붙은 말은 통과")
ok(gg.reason("아이곰탕") == "other_variety" and gg.reason("아기곰탕") == "other_variety", "먹는 대상이 다른 말(아이·아기)")
ok(gg.reason("사리곰탕") == "other_form" and gg.reason("곰탕라면") == "other_form", "면·라면 이름은 다른 형태")
ok(kf.Gate({"name": "진한 곰탕 500g"}, "곰탕", today=D14).reason("닭곰탕") is None,
   "상품 쪽 주재료를 모르면 「다르다」고 하지 않는다")
g_dak = kf.Gate({"name": "토종닭 닭곰탕 600g"}, "곰탕", today=D14)
ok(g_dak.reason("닭곰탕") is None and g_dak.reason("한우곰탕") == "other_variety", "닭곰탕 집에서는 거꾸로 — 닭 통과 · 한우 탈락")
g_bg = kf.Gate({"name": "플레인 베이글 5개입"}, "베이글", today=D14)
ok(g_bg.reason("플레인베이글") is None and g_bg.reason("아이스베이글") is None, "부록 B 그대로 — 플레인베이글 통과 · '아이스'는 대상 말이 아니다")
g_pet = kf.Gate({"name": "강아지 수제 육포 간식"}, "육포", today=D14)
ok(g_pet.reason("강아지육포") is None and g_pet.reason("애견육포") is None, "상품 쪽에 같은 대상(강아지)이 있으면 애견○○도 통과")
ok(kf.other_item_with_main("강아지육포", {"name": "수제 한우 육포 100g"}, "육포") == "other_variety", "사람용 육포 집의 강아지육포")
ok(kf.Gate({"name": "수제 한우 육포 100g"}, "육포", today=D14).reason("강아지육포") is not None, "사람용 육포 집의 강아지육포는 어느 사유로든 탈락")
ok(kf.Gate({"name": "예시 사리곰탕면 5입"}, "곰탕", today=D14).reason("사리곰탕") is None, "상품 쪽에 면 이름이 있으면 통과")
ok(kf.other_item_with_main("빼빼로", {"name": "파베초콜릿"}, "초콜릿") is None, "메인 키워드를 품지 않은 말은 이 판정을 받지 않는다")
# 면 판정이 엉뚱한 말을 빼지 않는가(2026-12-14 검증 지적 — '면수건'의 면은 소재, '고사리'는 나물)
g_tw = kf.Gate({"name": "호텔 수건 10장", "category": "생활/건강 > 욕실용품 > 수건/타월", "categoryLeaf": "수건/타월"}, "수건", today=D14)
ok(g_tw.reason("면수건") is None and g_tw.reason("순면수건") is None, "앞에 붙은 '면'은 소재다 — 면수건 · 순면수건 통과")
ok(kf.other_item_with_main("면행주", {"name": "주방 행주 5매", "category": "생활/건강 > 주방용품"}, "행주") is None, "면행주도 소재")
ok(kf.other_item_with_main("고사리나물", {"name": "건나물 모둠 200g", "category": "식품 > 농산물 > 나물"}, "나물") is None,
   "'고사리'의 사리는 면이 아니다")
ok(kf.other_item_with_main("곰탕면", {"name": "한우 곰탕 500g"}, "곰탕") == "other_form", "뒤에 붙은 '면'은 면 요리다 — 곰탕면")
ok(kf.other_item_with_main("쌀국수", {"name": "신동진 쌀 10kg"}, "쌀") == "other_form", "쌀 파는 집의 쌀국수는 다른 형태")
ok(kf.other_item_with_main("곰탕라면사리", {"name": "한우 곰탕 500g"}, "곰탕") == "other_form", "'○면사리'는 면이다")
# 독립 확인 2차 L3 — 앞에 붙은 면 이름은 쓰임새다(주방용품 · 그릇 · 육수). 종전에 통과하던 말을 빼지 않는다.
POT = {"name": "통3중 스테인리스 냄비 20cm", "category": "생활/건강 > 주방용품 > 냄비/솥 > 냄비", "tags": ["양수냄비", "인덕션냄비"]}
BOWL = {"name": "도자기 그릇 세트 4인", "category": "생활/건강 > 주방용품 > 식기 > 그릇", "tags": ["면기", "도자기그릇"]}
g_pot = kf.Gate(POT, "냄비", today=D14)
g_bowl = kf.Gate(BOWL, "그릇", today=D14)
ok(g_pot.reason("라면냄비") is None and g_pot.reason("우동냄비") is None and kf.other_item_with_main("컵라면냄비", POT, "냄비") is None,
   "L3: 냄비 파는 집의 '라면냄비'·'우동냄비'는 통과(앞에 붙은 면 이름은 쓰임새)")
ok(g_bowl.reason("국수그릇") is None and g_bowl.reason("라면그릇") is None and kf.other_item_with_main("칼국수그릇", BOWL, "그릇") is None,
   "L3: 그릇 파는 집의 '국수그릇'·'라면그릇'은 통과")
ok(kf.other_item_with_main("국수육수", {"name": "진한 멸치 육수 1L"}, "육수") is None, "L3: 육수 파는 집의 '국수육수'는 통과")
ok(g_pot.reason("냄비우동") == "other_form" and g_pot.reason("냄비라면") == "other_form",
   "L3: 뒤에 붙으면 면 요리다 — 냄비 파는 집의 '냄비우동'·'냄비라면'은 다른 형태")
ok(kf.other_item_with_main("컵라면", {"name": "스테인리스 캠핑 컵 300ml"}, "컵") == "other_form", "L3: 컵 파는 집의 '컵라면'은 다른 형태")
HAN = {"name": "", "store": "예시한우곰탕", "category": "식품 > 냉동/간편조리식품 > 국/탕/찌개", "categoryLeaf": "국/탕/찌개"}
ok(gg.reason("사리곰탕") == "other_form" and gg.reason("곰탕라면") == "other_form" and gg.reason("곰탕면") == "other_form"
   and kf.other_item_with_main("곰탕칼국수", HAN, "곰탕") == "other_form", "L3: 곰탕 쪽 판정은 그대로 — 사리곰탕 · 곰탕라면 · 곰탕칼국수 · 곰탕면")
# 독립 확인 3차 L3 — 앞에 붙은 면 이름은 **먹는 것 앞이면 품목을 바꾼다**(우동밀키트 ≠ 스테이크 밀키트). 도구·그릇 앞에서만 쓰임새다.
KIT = {"name": "스테이크 밀키트 2인분", "category": "식품 > 냉동/간편조리식품 > 밀키트", "categoryLeaf": "밀키트"}
ok(kf.other_item_with_main("우동밀키트", KIT, "밀키트") == "other_form" and kf.other_item_with_main("칼국수밀키트", KIT, "밀키트") == "other_form"
   and kf.Gate(KIT, "밀키트", today=D14).reason("우동밀키트") is not None,
   "L3(3차): 식품 — 앞에 붙은 면 이름은 다른 상품이다(우동밀키트 · 칼국수밀키트)")
ok(kf.other_item_with_main("스테이크밀키트", KIT, "밀키트") is None and kf.other_item_with_main("캠핑밀키트", KIT, "밀키트") is None
   and kf.other_item_with_main("우동밀키트", dict(KIT, name="우동 밀키트 2인분"), "밀키트") is None,
   "L3(3차): 식품 — 같은 상품을 부르는 말 · 면 이름이 아닌 말 · 상품 쪽에 그 면이 있으면 통과")
ok(kf.other_item_with_main("라면냄비", {"name": "통3중 스테인리스 냄비"}, "냄비") is None
   and kf.other_item_with_main("국수그릇", {"name": "도자기 그릇 세트"}, "그릇") is None
   and kf.other_item_with_main("우동밀키트", {"name": "스테이크 밀키트"}, "밀키트") == "other_form"
   and kf.other_item_with_main("면수건", {"name": "호텔 수건 10장", "category": "생활/건강 > 욕실용품 > 수건"}, "수건") is None,
   "L3(3차): 분류를 모르면 메인 키워드가 도구·그릇 말일 때만 쓰임새로 본다 · 앞에 붙은 '면'은 소재")
TTEOK = {"name": "국물 떡볶이 밀키트", "category": "식품 > 냉동/간편조리식품 > 떡볶이"}
STOCK = {"name": "진한 멸치 육수 1L", "category": "식품 > 소스/드레싱 > 육수"}
ok(kf.other_item_with_main("라면떡볶이", TTEOK, "떡볶이") == "other_form" and kf.other_item_with_main("우동전골", {"name": "소고기 전골"}, "전골") == "other_form"
   and kf.other_item_with_main("국수육수", STOCK, "육수") is None and kf.other_item_with_main("라면김치", {"name": "포기김치 3kg"}, "김치") is None
   and kf.other_item_with_main("라면냄비세트", {"name": "양수 냄비 세트"}, "냄비세트") is None,
   "L3(3차): 먹는 것 — 면에 곁들이는 것(육수 · 김치)만 쓰임새, 그 밖(떡볶이 · 전골)은 다른 상품 · '냄비세트'는 도구")
ok(kf._is_food(KIT) is True and kf._is_food(POT) is None and kf._is_food({"name": "x"}) is None, "L3(3차): 먹는 것으로 확인되는지만 분류로 본다(그 밖은 모름)")
# 독립 확인 4차 L3 — 맨 위 분류가 '식품'이 아니어도 먹는 것은 많다. 「먹는 것이 아니다」는 확실할 때만(모르면 엄격한 쪽).
BABY = {"name": "한우 이유식 중기 6팩"}
ok(kf.other_item_with_main("우동이유식", dict(BABY, category="식품 > 이유식"), "이유식") == "other_form"
   and kf.other_item_with_main("우동이유식", dict(BABY, category="출산/육아 > 이유식"), "이유식") == "other_form"
   and kf.other_item_with_main("우동밀키트", {"name": "스테이크 밀키트", "category": "가공식품 > 밀키트"}, "밀키트") == "other_form"
   and kf.other_item_with_main("라면간식", {"name": "강아지 닭가슴살 간식", "category": "생활/건강 > 반려동물 > 간식"}, "간식") == "other_form",
   "L3(4차): 맨 위 분류가 '식품'이 아니어도 먹는 것이면 앞에 붙은 면 이름은 다른 상품이다(출산/육아 > 이유식 · 가공식품 · 반려동물 간식)")
ok(kf._is_food({"category": "출산/육아 > 이유식"}) is True and kf._is_food({"category": "가공식품 > 밀키트"}) is True
   and kf._is_food({"category": "출산/육아 > 이유식용품 > 이유식기"}) is None and kf._is_food({"category": "생활/건강 > 주방용품 > 식품보관용기"}) is None
   and kf._is_food({"category": "출산/육아 > 유아용품 > 유아식"}) is None
   and kf._is_food({"category": "디지털/가전 > 주방가전 > 전기포트"}) is None and kf._is_food({"category": "생활/건강>수납/정리용품"}) is None
   and kf._is_food({"category": "여가/생활편의 > 상품권"}) is None and kf._is_food({"category": "출산/육아"}) is None
   and kf._is_food({"category": " > "}) is None,
   "L3(4차 · 5차): 먹는 것 표지만 있으면 먹는 것 · 그 밖(도구 표지 · 겹침 · 없음)은 모두 모름 — 「먹는 것이 아니다」는 분류로 정하지 않는다")
ok(kf.other_item_with_main("라면용기", {"name": "밀폐 용기 3종", "category": "생활/건강 > 주방용품 > 식품보관용기"}, "용기") is None
   and kf.other_item_with_main("우동유아식", {"name": "소고기 유아식", "category": "출산/육아 > 유아용품 > 유아식"}, "유아식") == "other_form"
   and kf.other_item_with_main("라면냉장고", {"name": "김치냉장고 200L", "category": "디지털/가전 > 주방가전 > 김치냉장고"}, "냉장고") == "other_form",
   "L3(4차): 표지가 겹치면 모름으로 보고 메인 키워드의 도구 말로만 가른다(용기는 통과 · 도구 말이 아니면 엄격한 쪽)")
ok(kf.other_item_with_main("우동상품권", {"name": "외식 상품권", "category": "여가/생활편의 > 상품권"}, "상품권") == "other_form"
   and kf.other_item_with_main("라면포트", {"name": "전기 포트 1L", "category": "디지털/가전 > 주방가전 > 전기포트"}, "포트") is None
   and kf.other_item_with_main("국수건조대", {"name": "스텐 건조대", "category": "생활/건강 > 주방용품 > 건조대"}, "건조대") is None
   and kf.other_item_with_main("국수건조대", {"name": "스텐 건조대"}, "건조대") is None
   and kf.other_item_with_main("국수육수", {"name": "멸치 육수", "category": "출산/육아 > 이유식"}, "육수") is None,
   "L3(4차): 모르는 분류는 엄격한 쪽 · 확실한 도구 분류와 도구 말은 통과 · 곁들이는 것은 어느 분류든 통과")
# 독립 확인 5차 L3 — 분류는 「먹는 것이 아니다」를 확정하지 못한다. 통과는 메인 키워드의 말(도구 · 곁들임)로만 정한다.
RATION = {"name": "볶음밥 비상식량 10식"}
ok(kf.other_item_with_main("우동비상식량", dict(RATION, category="스포츠/레저 > 캠핑 > 비상식량"), "비상식량") == "other_form"
   and kf.other_item_with_main("우동비상식량", dict(RATION, category="비상식량"), "비상식량") == "other_form"
   and kf.other_item_with_main("우동비상식량", RATION, "비상식량") == "other_form"
   and kf.other_item_with_main("라면보충제", {"name": "단백질 보충제", "category": "스포츠/레저 > 헬스 > 보충제"}, "보충제") == "other_form"
   and kf.other_item_with_main("우동쿠폰", {"name": "모바일 쿠폰", "category": "디지털/가전 > e쿠폰"}, "쿠폰") == "other_form",
   "L3(5차): 먹는 것 없는 대분류 아래여도 메인 키워드가 도구 말이 아니면 앞에 붙은 면 이름은 다른 상품이다(스포츠/레저 > 캠핑 > 비상식량)")
ok(all(kf.other_item_with_main("라면" + w, {"name": "주방 " + w, "category": c}, w) is None
       for w in ("냄비", "그릇", "용기", "포트", "면기", "젓가락") for c in ("생활/건강 > 주방용품", "스포츠/레저 > 캠핑 > 취사용품", ""))
   and kf.other_item_with_main("라면냄비", {"name": "냄비 밀키트", "category": "식품 > 밀키트"}, "냄비") == "other_form",
   "L3(5차): 도구·그릇 말로 끝나면 어느 분류든 통과 · 먹는 것으로 확인되면 도구 말로 끝나도 통과시키지 않는다")
ok(kf.other_item_with_main("라면치즈볼", {"name": "바삭 치즈볼 1kg"}, "치즈볼") == "other_form"
   and kf.other_item_with_main("라면믹싱볼", {"name": "스텐 믹싱볼 3종"}, "믹싱볼") is None,
   "L3(5차): 먹는 것 이름으로도 끝나는 말('볼')은 도구 말 목록에 두지 않는다(치즈볼 · 믹싱볼)")
# L3(6차) — 도구·그릇 말 앞이 분량을 세는 말이면 그것은 먹는 것이다('국밥 한 그릇' · '떡볶이 2컵'). 분류가 없어도 통과시키지 않는다.
SERVING = [("국밥한그릇", "우동국밥한그릇"), ("국밥 한 그릇", "우동 국밥 한 그릇"), ("떡볶이2컵", "라면떡볶이2컵"), ("떡볶이 두 컵", "라면떡볶이두컵"),
           ("모둠회한접시", "우동모둠회한접시"), ("닭갈비2인분팬", "우동닭갈비2인분팬"), ("과일한컵", "국수과일한컵"), ("찌개반냄비", "라면찌개반냄비")]
ok(all(kf.other_item_with_main(c, {"name": m}, m) == "other_form" for m, c in SERVING),
   "L3(6차): 도구 말 앞이 분량을 세는 말이면 먹는 것으로 보고 통과시키지 않는다: %s"
   % [(m, c) for m, c in SERVING if kf.other_item_with_main(c, {"name": m}, m) != "other_form"])
TOOLS6 = [("스텐 냄비", "라면스텐냄비"), ("24cm 팬", "우동24cm팬"), ("3인용 냄비", "라면3인용냄비"), ("500ml 컵", "라면500ml컵"), ("종이컵", "라면종이컵"),
          ("국수그릇", "칼국수국수그릇"), ("냄비세트", "라면냄비세트")]
ok(all(kf.other_item_with_main(c, {"name": m}, m) is None for m, c in TOOLS6),
   "L3(6차): 크기·용량·재질이 붙은 도구 말은 그대로 통과한다: %s" % [(m, c) for m, c in TOOLS6 if kf.other_item_with_main(c, {"name": m}, m) is not None])
ok(kf._ends_with_tool("냄비") and kf._ends_with_tool("양수냄비") and not kf._ends_with_tool("국밥한그릇") and not kf._ends_with_tool("만두그릇")
   and not kf._ends_with_tool("치즈볼") and not kf._ends_with_tool("밀키트"),
   "L3(6차): 세는 말처럼 보이기만 해도 도구로 보지 않는다('만두그릇' — 통과시키지 않는 쪽)")
# L3(7차) — 독립 확인 6차: 글자 폭만 다른 숫자('２컵')는 분량으로 읽지 못해 통과시켰고, 치수를 뒤에 쓴 냄비('스텐 냄비 20cm')는 도구로 읽지 못해 뺐다.
#   분량은 「도구 말 바로 앞」의 세는 말로만 읽는다(글자 폭이 달라도 같게) · 도구 말 뒤에 붙은 치수·개수는 분량이 아니다.
SERVING7 = [("떡볶이 ２컵 세트", "라면떡볶이２컵세트"), ("떡볶이 2컵 세트", "라면떡볶이2컵세트"), ("떡볶이 ２컵 세트", "라면 떡볶이 ２컵 세트"),
            ("떡볶이 ②컵", "라면떡볶이②컵"), ("떡볶이 다섯 컵", "라면떡볶이다섯컵"), ("국밥 여러 그릇", "우동국밥여러그릇"), ("떡볶이 10컵", "라면떡볶이10컵"),
            ("국밥 한 그릇 포장", "우동국밥한그릇포장"), ("떡볶이 ２인분 컵", "라면떡볶이２인분컵"), ("18 냄비", "라면18냄비"),
            ("떡볶이 0.5컵", "라면떡볶이0.5컵"), ("떡볶이 1/2컵", "라면떡볶이1/2컵"), ("떡볶이 300g 컵", "라면떡볶이300g컵"), ("떡볶이 ３００ｇ 컵", "라면떡볶이３００ｇ컵"),
            ("국밥 두어 그릇", "우동국밥두어그릇"), ("국밥 서너 그릇", "우동국밥서너그릇")]
ok(all(kf.other_item_with_main(c, {"name": m}, m) == "other_form" for m, c in SERVING7),
   "L3(7차): 도구 말 바로 앞의 분량은 글자 폭이 달라도 · 우리말 수여도 분량으로 읽는다: %s"
   % [(m, c) for m, c in SERVING7 if kf.other_item_with_main(c, {"name": m}, m) != "other_form"])
TOOLS7 = [("스텐 냄비 20cm", "라면스텐냄비20cm"), ("스텐 냄비 20cm", "라면용 스텐 냄비 20cm"), ("스텐 냄비 20cm", "라면스텐냄비"), ("20cm 스텐 냄비", "라면20cm스텐냄비"),
          ("스텐 냄비 ２０cm", "라면스텐냄비"), ("스텐 냄비 2개", "라면스텐냄비"), ("스텐 냄비 2개 세트", "라면스텐냄비"), ("스텐 304 냄비", "라면 스텐 304 냄비"),
          ("머그컵 350ml 4개", "라면머그컵"), ("머그컵 350ml 4개", "라면 머그컵 350ml 4개")]
ok(all(kf.other_item_with_main(c, {"name": m}, m) is None for m, c in TOOLS7),
   "L3(7차): 도구 말 뒤에 붙은 치수·개수 · 세 자리 규격 번호는 분량이 아니다(치수를 앞에 쓰든 뒤에 쓰든 같다): %s"
   % [(m, c) for m, c in TOOLS7 if kf.other_item_with_main(c, {"name": m}, m) is not None])
ok(kf._serving_before_tool("떡볶이2컵세트") and kf._serving_before_tool("국밥한그릇포장") and kf._serving_before_tool("떡볶이２컵")
   and not kf._serving_before_tool("스텐냄비20cm") and not kf._serving_before_tool("스텐304냄비") and not kf._serving_before_tool("20cm냄비")
   and not kf._serving_before_tool("냄비") and not kf._serving_before_tool("") and not kf._serving_before_tool("500ml컵")
   and kf._serving_before_tool("떡볶이0.5컵") and kf._serving_before_tool("떡볶이300g컵") and not kf._serving_before_tool("머그컵350ml4개"),
   "L3(7차): 분량은 도구 말 바로 앞의 세는 말(한두 자리 수 · 우리말 수 · 무게 · 인분)일 때만이다(길이·부피 치수는 그릇 크기)")
# 선언한 한계 — 목록 밖의 세는 말은 분량으로 읽지 못한다. 분류가 먹는 것으로 확인되면 그때도 통과하지 않는다.
ok(kf.other_item_with_main("우동국밥열그릇", {"name": "국밥 열 그릇"}, "국밥 열 그릇") is None
   and kf.other_item_with_main("우동국밥열그릇", {"name": "국밥 열 그릇", "category": "식품 > 간편조리식품 > 국"}, "국밥 열 그릇") == "other_form",
   "L3(7차 · 선언한 한계): 목록 밖의 세는 말('열 그릇')은 분류가 없으면 통과한다 — 이 줄이 깨지면 조건 글의 한계 문장도 함께 고친다")

# L3(8차) — 독립 확인 7차: 같은 냄비인데 치수를 '20cm' 로 쓰면 통과하고 '20㎝' · '２０ｃｍ' 로 쓰면 빠졌다(단위를 떼는 자리가 글자 폭을 맞추기 전이었다).
#   '2인용'을 앞에 쓰면 통과하고 뒤에 쓰면 빠졌다. 이 모듈의 판정은 모두 글자 폭을 맞춘 꼴(_kw)로 본다 — 폭만 다르게 적은 말은 판정이 같다.
TOOLS8 = [("스텐 냄비 20㎝", "라면 스텐 냄비 20㎝"), ("스텐 냄비 ２０ｃｍ", "라면 스텐 냄비 ２０ｃｍ"), ("스텐 냄비 ２０ｃｍ", "라면스텐냄비20cm"),
          ("스텐 냄비 20cm", "라면 스텐 냄비 ２０ｃｍ"), ("스텐 냄비 20㎝", "라면스텐냄비"), ("스텐 냄비 ２０㎜", "라면 스텐 냄비 ２０㎜"),
          ("스텐 냄비 2인용", "라면 스텐 냄비 2인용"), ("스텐 냄비 ２인용", "라면 스텐 냄비 ２인용"), ("2인용 스텐 냄비", "라면 2인용 스텐 냄비"),
          ("스텐 냄비 2인용", "라면스텐냄비"), ("스텐 냄비 2인용 세트", "라면 스텐 냄비 2인용 세트"), ("머그컵 ３５０㎖", "라면 머그컵 ３５０㎖"),
          ("육수 500ml", "국수 육수 500ml"), ("육수 ５００ｍｌ", "국수 육수 ５００ｍｌ"), ("육수 500㎖", "국수 육수 500㎖"), ("ＳＴＥＮ 냄비", "라면 sten 냄비")]
ok(all(kf.other_item_with_main(c, {"name": m}, m) is None for m, c in TOOLS8),
   "L3(8차): 치수·인원 표기는 글자 폭이 달라도 · 도구 말 앞에 쓰든 뒤에 쓰든 같은 도구다: %s"
   % [(m, c) for m, c in TOOLS8 if kf.other_item_with_main(c, {"name": m}, m) is not None])
ok(kf.strip_modifiers("스텐 냄비 20㎝") == kf.strip_modifiers("스텐 냄비 ２０ｃｍ") == kf.strip_modifiers("스텐 냄비 20cm") == kf.strip_modifiers("스텐 냄비 2인용") == "스텐냄비"
   and kf._kw(" ２０ｃｍ ＡＢ㎝ ") == "20cmabcm" and kf.nospace(" ２０ｃｍ ") == "２０ｃｍ",
   "L3(8차): 꾸밈말 떼기는 글자 폭을 맞춘 뒤 단위를 뗀다 · 문장 검사용 nospace 는 종전대로 폭을 건드리지 않는다")


def _wide8(t):
    """반각 숫자·영문자를 전각으로 — 폭만 다른 같은 말."""
    return "".join(chr(ord(ch) + 0xFEE0) if ("0" <= ch <= "9" or "a" <= ch <= "z" or "A" <= ch <= "Z") else ch for ch in t)


_PAIRS8 = SERVING + TOOLS6 + SERVING7 + TOOLS7 + TOOLS8
_same8 = [(m, c) for m, c in _PAIRS8
          if not (kf.other_item_with_main(c, {"name": m}, m) == kf.other_item_with_main(_wide8(c), {"name": _wide8(m)}, _wide8(m))
                  == kf.other_item_with_main(_wide8(c), {"name": m}, m) == kf.other_item_with_main(c, {"name": _wide8(m)}, _wide8(m)))]
ok(len(_PAIRS8) > 50 and not _same8, "L3(8차): 숫자·영문자를 전각으로 바꿔 적어도 판정이 같다(상품 · 메인 키워드 · 후보 어느 쪽을 바꾸든): %s" % _same8)
_gate8 = [(m, c) for m, c in _PAIRS8 if kf.Gate({"name": m}, m).reason(c) != kf.Gate({"name": _wide8(m)}, _wide8(m)).reason(_wide8(c))]
ok(not _gate8, "L3(8차): 판정기(Gate) 전체로도 같다: %s" % _gate8)
ok(kf.other_item_with_main("라면 떡볶이 2인분 컵", {"name": "떡볶이 2인분 컵"}, "떡볶이 2인분 컵") == "other_form"
   and kf.other_item_with_main("라면 국밥 2인용", {"name": "국밥 2인용"}, "국밥 2인용") == "other_form"
   and kf.other_item_with_main("라면 떡볶이 ２컵 2인용", {"name": "떡볶이 ２컵 2인용"}, "떡볶이 ２컵 2인용") == "other_form",
   "L3(8차): '인용'을 떼도 먹는 것은 먹는 것이다('2인분' · 분량이 앞에 온 '2컵' · 도구 말이 없는 '국밥')")
# 선언한 한계 — 꾸밈말 떼기가 모르는 말(목록 밖 단위 · 크기 말)이 도구 말 **뒤**에 남으면 도구 말로 끝나지 않아 통과하지 않는다(빠지는 쪽).
LIMIT8 = [("스텐 냄비 28센티", "라면 스텐 냄비 28센티"), ("스텐 냄비 18호", "라면 스텐 냄비 18호"), ("스텐 냄비 대형", "라면 스텐 냄비 대형"),
          ("국수 그릇 5p", "칼국수 국수 그릇 5p"), ("스텐 냄비 20x10cm", "라면 스텐 냄비 20x10cm")]
ok(all(kf.other_item_with_main(c, {"name": m}, m) == "other_form" for m, c in LIMIT8)
   and kf.other_item_with_main("라면 대형 스텐 냄비", {"name": "대형 스텐 냄비"}, "대형 스텐 냄비") is None,
   "L3(8차 · 선언한 한계): 목록 밖 단위('28센티' · '18호' · '5p' · '20x10cm')나 크기 말('대형')이 도구 말 뒤에 붙으면 통과하지 않는다 — 이 줄이 깨지면 조건 글의 한계 문장도 함께 고친다: %s"
   % [(m, c, kf.other_item_with_main(c, {"name": m}, m)) for m, c in LIMIT8])
# 「통과」를 기대하는 줄이 판정 없이 지나간 것(후보가 메인 키워드를 품지 않아 볼 것이 없던 것)이 아니어야 한다 — 7차 시험에 그런 줄이 둘 있었다.
_empty8 = [(m, c) for m, c in TOOLS6 + TOOLS7 + TOOLS8 + LIMIT8 if not kf._attached_sides(c, m)]
ok(not _empty8, "L3(8차): 통과를 기대하는 시험 줄은 모두 실제로 판정을 받는다(빈 통과 없음): %s" % _empty8)


# L3(9차) — 독립 확인 8차: 폭을 맞추는 일이 「나누기」보다 뒤에 있었다.
#   ① 상품명 '사각/냄비' 는 핵심어가 '사각' · '냄비' 인데 전각 빗금 · 전각 쉼표로 적으면 '사각' 하나였다 → 관련어 '냄비' 가 no_core 로 빠졌다.
#   ② 분류 '스포츠/레저 > 합성식품' 의 빗금 · 꺾쇠만 전각으로 적으면 '라면합성컵' 판정이 뒤집혔다(_is_food 가 원문을 '>' 로 나눴다).
#   상품명 · 스토어 · 분류는 나누기 **전에** 폭부터 맞춘다(_pf · _leaf). 「메인 키워드와 같다」는 대조는 Gate.is_main 한 곳에서 한다.
def _wide9(t):
    """ASCII 글자 전부(문장 부호 포함)를 전각으로 · 공백은 전각 공백으로 — 폭만 다른 같은 글."""
    return "".join(chr(0x3000) if ch == " " else (chr(ord(ch) + 0xFEE0) if "!" <= ch <= "~" else ch) for ch in t)


def _punct9(t):
    """문장 부호만 전각으로."""
    return "".join(chr(ord(ch) + 0xFEE0) if "!" <= ch <= "~" and not ch.isalnum() else ch for ch in t)


_NAMES9 = ["사각/냄비", "사각,냄비", "사각 냄비", "사각(냄비)", "사각[냄비]", "사각·냄비", "사각 / 냄비", "(사각) 냄비, 20cm"]
_g9 = kf.Gate({"name": "사각/냄비"}, "사각냄비", TODAY)
ok(_g9.cores == ["사각냄비", "사각", "냄비"] and _g9.reason("냄비") is None, "L3(9차): 기준 — '사각/냄비' 의 핵심어는 사각 · 냄비이고 관련어 '냄비' 는 통과한다: %s" % _g9.cores)
_bad9 = [(n, f.__name__) for n in _NAMES9 for f in (_wide9, _punct9)
         if kf.Gate({"name": f(n)}, "사각냄비", TODAY).cores != kf.Gate({"name": n}, "사각냄비", TODAY).cores
         or kf.Gate({"name": f(n)}, "사각냄비", TODAY).reason("냄비") != kf.Gate({"name": n}, "사각냄비", TODAY).reason("냄비")
         or kf.Gate({"name": f(n)}, "사각냄비", TODAY).anchors != kf.Gate({"name": n}, "사각냄비", TODAY).anchors]
ok(not _bad9 and all(kf.Gate({"name": _punct9(n)}, "사각냄비", TODAY).reason("냄비") is None for n in _NAMES9),
   "L3(9차): 상품명의 구분 기호(빗금 · 쉼표 · 괄호 · 공백)를 전각으로 적어도 같은 토막으로 나뉜다 — 핵심어 · 기준 · 판정이 같다: %s" % _bad9)
ok(kf.anchors({"name": _punct9("사각/냄비")}, "사각냄비") == kf.anchors({"name": "사각/냄비"}, "사각냄비")
   and kf.core_anchors({"name": _punct9("사각,냄비")}, "사각냄비") == ["사각냄비", "사각", "냄비"],
   "L3(9차): 판정기를 거치지 않고 함수를 따로 불러도 같다(anchors · core_anchors)")

_CATS9 = ["스포츠/레저 > 합성식품", "스포츠／레저 > 합성식품", "스포츠/레저 ＞ 합성식품", "스포츠／레저＞합성식품", _wide9("스포츠/레저 > 합성식품")]
_cat9 = [(c, kf._is_food({"category": c}), kf.Gate({"name": "합성컵", "category": c}, "합성컵", TODAY).reason("라면합성컵")) for c in _CATS9]
ok(all(food is None and why is None for _, food, why in _cat9),
   "L3(9차): 분류 경로의 빗금 · 꺾쇠를 전각으로 적어도 같은 분류로 읽는다('스포츠/레저' 아래 '식품' 은 먹는 것으로 확정하지 않는다 → '라면합성컵' 통과): %s" % _cat9)
ok(kf._is_food({"category": "식품＞축산물"}) is True and kf._is_food({"category": "식품>축산물"}) is True
   and kf.Gate({"name": "합성컵", "category": "식품＞합성식품"}, "합성컵", TODAY).reason("라면합성컵") == "other_form",
   "L3(9차): 먹는 것으로 확인되는 분류는 꺾쇠를 전각으로 적어도 먹는 것이다(통과시키지 않는다)")
# 끝 분류 — 경로를 전각 꺾쇠로 적으면 끝 분류 칸에 경로가 통째로 들어온다(제안서 재료가 '>' 로 나누기 때문). 그때도 같은 끝 분류를 본다.
ok(kf._leaf({"categoryLeaf": "식빵/베이글"}) == "식빵/베이글" and kf._leaf({"categoryLeaf": "식품＞빵＞식빵／베이글"}) == "식빵/베이글"
   and kf._leaf({"category": "식품 > 빵 > 베이글"}) == "" and kf._leaf({"category": "식품 ＞ 빵 ＞ 베이글"}, fallback=True) == "베이글"
   and kf._leaf({}) == "" and kf._leaf(None, fallback=True) == "",
   "L3(9차): 끝 분류는 폭을 맞춘 뒤 '>' 로 다시 나눈 마지막 조각이다(없으면 빈 글)")
ok(kf.core_anchors({"name": "모둠 세트", "categoryLeaf": "식빵／베이글"}, "식빵베이글") == kf.core_anchors({"name": "모둠 세트", "categoryLeaf": "식빵/베이글"}, "식빵베이글")
   == ["식빵베이글", "식빵", "베이글"]
   and kf.anchors({"name": "모둠 세트", "categoryLeaf": "식품＞빵＞베이글"}, "x") == kf.anchors({"name": "모둠 세트", "categoryLeaf": "베이글"}, "x") == ["모둠", "베이글"],
   "L3(9차): 끝 분류의 빗금을 전각으로 적어도 같은 토막으로 나뉘고(핵심어), 경로가 통째로 들어와도 끝 분류만 기준이 된다: %s / %s"
   % (kf.core_anchors({"name": "모둠 세트", "categoryLeaf": "식빵／베이글"}, "식빵베이글"), kf.anchors({"name": "모둠 세트", "categoryLeaf": "식품＞빵＞베이글"}, "x")))
_bagel9 = [{"name": "플레인 베이글", "category": "식품 > 빵 > 식빵/베이글", "categoryLeaf": "식빵/베이글"},
           {"name": "플레인 베이글", "category": "식품 > 빵 > 식빵／베이글", "categoryLeaf": "식빵／베이글"},
           {"name": "플레인 베이글", "category": "식품＞빵＞식빵／베이글", "categoryLeaf": "식품＞빵＞식빵／베이글"},
           {"name": "플레인 베이글", "category": "식품 ＞ 빵 ＞ 식빵，베이글"},
           {"name": "플레인　베이글", "category": "식품>빵>식빵·베이글", "categoryLeaf": "식빵·베이글"}]
_bg9 = [(p_.get("categoryLeaf") or p_["category"], kf.Gate(p_, "베이글", TODAY).reason("베이글빵"), kf.Gate(p_, "베이글", TODAY).cores) for p_ in _bagel9]
ok(all(why is None for _, why, _c in _bg9) and len({tuple(c) for _, _w, c in _bg9}) == 1,
   "L3(9차): 끝 분류 '식빵/베이글' 을 전각 빗금 · 쉼표 · 꺾쇠로 적어도 '베이글빵' 은 같은 상품이고 핵심어도 같다: %s" % _bg9)

# 메인 키워드 자신 — 폭 · 공백 · 대소문자만 다른 것도 같은 말이다. 대조는 Gate.is_main 한 곳.
_gm9 = kf.Gate({"name": "합성패딩"}, "합성패딩２０", TODAY)
ok(all(_gm9.is_main(k) for k in ("합성패딩２０", "합성패딩20", "합성패딩 20", "합성 패딩　２０", " 합성패딩20 "))
   and not any(_gm9.is_main(k) for k in ("합성패딩", "합성패딩200", "", None))
   and kf.Gate({"name": "x"}, "ABC 원두", TODAY).is_main("ａｂｃ원두") and kf.kw_key(" ＡＢ ㎝ ") == "abcm" == kf._kw("ab cm"),
   "L3(9차): 메인 키워드와 같은 말인지는 폭 · 공백 · 대소문자를 맞춘 열쇠로 본다(is_main · kw_key)")
_sp9 = _gm9.split([{"keyword": "합성패딩２０"}, {"keyword": "합성패딩20"}, {"keyword": "합성패딩 20"}])
ok(_sp9 == ([], []), "L3(9차): 메인 키워드 자신은 어느 표기로 들어와도 통과 · 탈락 어느 쪽에도 넣지 않는다: %s" % (_sp9,))
ok(kf.text_key(" ＢＥＳＴ 냄비 ２０㎝ ") == " best 냄비 20cm " and kf.text_key(None) == "", "L3(9차): text_key 는 폭 · 대소문자만 맞추고 공백은 둔다")

# 구조 — 상품 정보를 원문 그대로 읽는 자리가 다시 생기면 이 시험이 묻는다(상품명 · 스토어 · 분류는 _pf, 태그는 _tags 로만 읽는다).
_src9 = open(os.path.join(os.path.dirname(os.path.abspath(kf.__file__)), "keyword_fit.py"), encoding="utf-8").read()
_reads9 = [ln.strip() for ln in _src9.splitlines() if re.search(r"(?<![.\w])product(?:\s+or\s+\{\}\))?\s*(?:\.get\(|\[)", ln)]
ok(len(_reads9) == 2 and any("_nfkc(" in ln for ln in _reads9) and any('"tags"' in ln for ln in _reads9),
   "L3(9차 · 구조): 상품 정보를 읽는 줄은 _pf 와 _tags 둘뿐이다: %s" % _reads9)
# 낱말 목록도 같은 꼴 — 목록의 말을 판정에 쓰는 꼴(_kw)로 바꾼 것이 그 목록에 있어야 한다(폭이 다른 말이 목록에 들어오면 영영 맞지 않는다).
def _flat9(o):
    if isinstance(o, str):
        yield o
    elif isinstance(o, dict):
        for k_, v_ in o.items():
            for x in _flat9(k_):
                yield x
            for x in _flat9(v_):
                yield x
    elif isinstance(o, (tuple, list, set, frozenset)):
        for v_ in o:
            for x in _flat9(v_):
                yield x


_LISTS9 = ("GENERIC_MODIFIERS", "NOISE_WORDS", "INFO_INTENT_WORDS", "SEASON_WORDS", "OTHER_FORM_WORDS", "_FORM_SAME_SPELLING", "_FORM_KINDS",
           "_BRAND_SUFFIXES", "MEAT_KINDS", "AUDIENCE_GROUPS", "NOODLE_WORDS", "NONFOOD_HEADS", "NOODLE_SIDE_HEADS",
           "FOOD_CATEGORY_MARKS", "NONFOOD_TOP_CATEGORIES", "NONFOOD_CATEGORY_MARKS")
_off9 = [(n, w) for n in _LISTS9 for ws in [list(_flat9(getattr(kf, n)))] for w in ws if kf._kw(w) not in ws]
ok(not _off9 and all(len(list(_flat9(getattr(kf, n)))) >= 3 for n in _LISTS9), "L3(9차 · 구조): 낱말 목록은 판정에 쓰는 꼴로 적혀 있다: %s" % _off9)

# 판정기 전체 — 상품명 · 분류 · 스토어 · 태그 · 메인 키워드 · 후보를 저마다 전각으로 바꿔도 사유가 같다.
_CASES9 = [({"name": "사각/냄비"}, "사각냄비", "냄비"), ({"name": "사각,냄비 (20cm) [스텐]"}, "사각냄비", "스텐냄비"),
           ({"name": "사각,냄비 (20cm) [스텐]"}, "사각냄비", "라면 사각냄비 20cm"), ({"name": "합성컵", "category": "스포츠/레저 > 합성식품"}, "합성컵", "라면합성컵"),
           ({"name": "합성컵", "category": "식품 > 합성식품"}, "합성컵", "라면합성컵"),
           ({"name": "플레인 베이글 6개입", "category": "식품 > 빵 > 식빵/베이글", "categoryLeaf": "식빵/베이글"}, "베이글", "베이글빵"),
           ({"name": "플레인 베이글 6개입", "category": "식품 > 빵 > 식빵/베이글", "categoryLeaf": "식빵/베이글"}, "베이글", "크림치즈베이글"),
           ({"name": "ABC Coffee 원두 1kg (홀빈/분쇄)", "store": "ABC Roasters", "tags": ["홀빈", "abc원두"]}, "abc 원두 1kg", "홀빈 원두"),
           ({"name": "ABC Coffee 원두 1kg (홀빈/분쇄)", "store": "ABC Roasters", "tags": ["홀빈", "abc원두"]}, "abc 원두 1kg", "xyz 원두"),
           ({"name": "한우 곰탕 500g/2팩", "category": "식품 > 축산물 > 가공식품"}, "곰탕", "닭곰탕"),
           ({"name": "한우 곰탕 500g/2팩", "category": "식품 > 축산물 > 가공식품"}, "곰탕", "한우곰탕 500g")]


def _w9(prod, f):
    return {k_: ([f(t) for t in v_] if isinstance(v_, list) else f(v_)) for k_, v_ in prod.items()}


_inv9 = [(p_, m, c, f.__name__, where) for p_, m, c in _CASES9 for f in (_wide9, _punct9, _wide8, str.upper)
         for where, (pp, mm, cc) in (("상품", (_w9(p_, f), m, c)), ("메인", (p_, f(m), c)), ("후보", (p_, m, f(c))), ("모두", (_w9(p_, f), f(m), f(c))))
         if kf.Gate(pp, mm, TODAY).reason(cc) != kf.Gate(p_, m, TODAY).reason(c)]
ok(len(_CASES9) >= 10 and not _inv9, "L3(9차): 상품 정보 · 메인 키워드 · 후보 어느 쪽을 전각 · 대문자로 바꿔 적어도 판정기의 사유가 같다: %s" % _inv9[:6])
ok({kf.Gate(p_, m, TODAY).reason(c) for p_, m, c in _CASES9} >= {None, "other_form", "other_variety"},
   "L3(9차): 위 시험 줄에는 통과와 탈락이 함께 들어 있다(한쪽만 보는 시험이 아니다): %s" % [kf.Gate(p_, m, TODAY).reason(c) for p_, m, c in _CASES9])

# 선언한 한계 — 구분 기호 목록(공백 , / · ( ) [ ])은 폭을 맞춘 뒤에도 그대로다. 목록 밖 기호(- + | ㆍ)로만 이어 쓴 상품명은 한 덩어리로 보고,
#   한 덩어리에서는 메인 키워드와 겹치는 가장 긴 말 하나만 핵심어가 된다 → 관련어 한 줄이 빠진다(빠지는 쪽). 핵심어를 넓히면 엉뚱한 말이 통과한다.
LIMIT9 = ["사각-냄비", "사각+냄비", "사각|냄비", "사각" + chr(0x318D) + "냄비", "사각_냄비"]
ok(all(kf.Gate({"name": n}, "사각냄비", TODAY).reason("냄비") == "no_core" for n in LIMIT9),
   "L3(9차 · 선언한 한계): 목록 밖 기호로 이어 쓴 상품명은 한 덩어리로 본다('냄비' 한 줄이 빠진다) — 이 줄이 깨지면 조건 글의 한계 문장도 함께 고친다: %s"
   % [(n, kf.Gate({"name": n}, "사각냄비", TODAY).reason("냄비")) for n in LIMIT9])

# L3(10차) — 독립 확인 9차 ②: 정보 탐색어 표지는 키워드 열쇠에서 찾는다. 띄어 적든 붙여 적든 · 폭을 어떻게 적든 같은 키워드는 같은 결과다.
_g10 = kf.Gate({"name": "능이버섯 500g"}, "능이버섯", TODAY)
_SP10 = [("능이버섯 효능", True), ("능이버섯 만드는 법", True), ("능이버섯 보관 방법", True), ("능이버섯 1kg", False), ("자연산 능이버섯", False)]
_v10 = lambda k: (k, k.replace(" ", ""), " ".join(k.replace(" ", "")), _wide9(k), k.replace(" ", chr(0x3000)))   # noqa: E731



def _ii10(k):
    """판정기를 지난 줄에 「정보 탐색어」 표시가 붙었는가(공략에서만 빠진다) — 탈락한 줄이면 None."""
    p_, e_ = _g10.split([{"keyword": k}])
    return bool(p_[0].get("infoIntent")) if p_ else None


ok(all(kf.is_info_intent(x) is w and _ii10(x) is w for k, w in _SP10 for x in _v10(k)),
   "L3(10차): 정보 탐색어는 공백 · 폭을 어떻게 적어도 같은 결과다: %s" % [(x, kf.is_info_intent(x), _ii10(x)) for k, w in _SP10 for x in _v10(k) if _ii10(x) is not w][:4])
# ── K1(2026-12-15 · 후속) — 낱말 사이에 걸쳐 생긴 글자. 10차에 「선언한 한계」로 두었던 것을 고쳤다 ──
#   능이버섯 상품의 '발효능이버섯'(= '발효 능이버섯')은 '효능' 이 '발효' 의 끝 글자와 '능이버섯' 의 첫 글자에 걸쳐 생긴 것이다 — 정보 탐색어가 아니다.
#   근거는 공백이 아니라 **메인 키워드가 놓인 자리**다(관련어는 붙여 적혀 들어온다) — 띄어 적든 붙여 적든 · 폭을 어떻게 적든 같은 결과다.
#   믿는 것은 후보가 「앞말 + 메인 키워드 (+ 규격)」 꼴이고 메인 키워드가 한 번만 나올 때뿐이다(_guarded 의 네 조건) — 자리는 받은 열쇠 그대로에서 본다.
MAIN11 = "능이버섯"
EDGE11 = ["발효 능이버섯", "발효능이버섯", "발효" + chr(0x3000) + "능이버섯", "발 효 능 이 버 섯", "국산 발효 능이버섯", "발효능이버섯 1kg", "발효 능이버섯 2개"]
ok(all(_ii10(x) is False and _g10.reason(x) is None and not kf.is_info_intent(x, MAIN11) and kf.name_worthy(x, MAIN11) for k in EDGE11 for x in _v10(k)),
   "K1: 메인 키워드 앞 가장자리에 걸쳐 생긴 '효능' 은 정보 탐색어가 아니다(띄어 적든 붙여 적든 · 폭 · 앞에 꾸밈말 · 뒤에 규격을 덧붙여도 같다): %s"
   % [(x, _ii10(x), _g10.reason(x)) for k in EDGE11 for x in _v10(k) if _ii10(x) is not False][:4])
ok(all(kf.is_info_intent(k) and not kf.name_worthy(k) for k in EDGE11),
   "K1: 메인 키워드를 주지 않으면 종전 그대로다(글자 겹침) — 낱말 자리를 아는 것은 메인 키워드뿐이다")
# 메인 키워드에 꾸밈말 · 규격을 함께 적어도 같다 — 후보 안에서는 꾸밈말을 뗀 꼴('능이버섯')로 찾는다(main_forms · 이 모듈의 다른 판정과 같은 「메인 키워드」).
_gl11 = kf.Gate({"name": "능이버섯 1kg"}, "국산 능이버섯 1kg", TODAY)
ok(kf.main_forms("국산 능이버섯 1kg") == ["능이버섯"] and kf.main_forms("선물세트") == ["선물세트"] and kf.main_forms("수제 차") == [] and kf.main_forms("") == [] and kf.main_forms(None) == []
   and all(not kf.is_info_intent(x, "국산 능이버섯 1kg") and _gl11.reason(x) is None and not _gl11.split([{"keyword": x}])[0][0].get("infoIntent") for k in EDGE11 for x in _v10(k))
   and _gl11.split([{"keyword": "능이버섯 효능"}])[0][0].get("infoIntent") is True,
   "K1: 메인 키워드를 '국산 능이버섯 1kg' 처럼 적어도 같다 — 꾸밈말 · 규격을 뗀 꼴로 자리를 찾는다: %s" % kf.main_forms("국산 능이버섯 1kg"))
# 메인 키워드가 꾸밈말로 시작하면('배송 버섯') 그 앞의 진짜 꾸밈말('무료배송' + 버섯)을 걸친 글자로 보지 않는다 — 꾸밈말을 뗀 꼴('버섯')로만 자리를 찾기 때문이다.
_gd11 = kf.Gate({"name": "배송 버섯 500g"}, "배송 버섯", TODAY)
ok(kf.main_forms("배송 버섯") == ["버섯"] and kf.strip_modifiers("산지무료배송버섯", "배송 버섯") == kf.strip_modifiers("산지무료배송버섯") == "산지버섯"
   and _gd11.reason("산지 무료배송 버섯") is None and kf.strip_modifiers("고급선물세트메뉴", "세트 메뉴") == "메뉴",
   "K1: 메인 키워드가 꾸밈말로 시작해도 그 앞의 진짜 꾸밈말을 그대로 뗀다: %s" % kf.strip_modifiers("산지무료배송버섯", "배송 버섯"))
ok([_ii10(a_) for a_ in ("발효능이버섯", "발효 능이버섯")] == [False, False]
   and [bool(r_.get("infoIntent")) for r_ in _g10.split([{"keyword": "능이버섯 효능"}, {"keyword": "발효능이버섯"}, {"keyword": "발효 능이버섯 효능"}])[0]] == [True, False, True]
   and [bool(r_.get("infoIntent")) for r_ in _g10.split([{"keyword": "발효 능이버섯 효능"}, {"keyword": "발효능이버섯"}, {"keyword": "능이버섯 효능"}])[0]] == [True, False, True],
   "K1: 받은 순서와 무관하다 · 걸쳐 생긴 것만 살린다(같은 후보에 진짜 '효능' 이 따로 있으면 정보 탐색어다)")
# K1-a — 걸치지 않은 표지는 종전 그대로 정보 탐색어다. 표지가 어디에 놓였는지만 본다(사전은 그대로).
KEEP11 = ["능이버섯 효능", "효능 능이버섯", "능이버섯 만드는 법", "발효 능이버섯 보관법", "능이버섯 효능 발효", "능이버섯 부작용"]
ok(all(_ii10(x) is True and kf.is_info_intent(x, MAIN11) and not kf.name_worthy(x, MAIN11) for k in KEEP11 for x in _v10(k)),
   "K1-a: 메인 키워드에 걸치지 않은 표지는 그대로 정보 탐색어다: %s" % [(k, _ii10(k)) for k in KEEP11 if _ii10(k) is not True])
# 메인 키워드 자리를 믿는 조건(_guarded) — 하나라도 아니면 종전처럼 사전 낱말이다(모르면 종전대로 · 빠지는 쪽).
#   뒤 끝 — 사전 낱말이 메인 키워드의 뒤 끝을 넘어가면 믿지 않는다. 끝에 붙은 '추천' · '후기' 는 진짜가 대부분이다('냉장고 추천' ← 고추).
_gc11 = kf.Gate({"name": "청양 고추 1kg"}, "고추", TODAY)
ok(_gc11.reason("냉장고 추천") == "modifier_only" and _gc11.reason("중고추천") == "low_overlap" and _gc11.reason("고추 천연") == "low_overlap"
   and kf.strip_modifiers("냉장고추천", "고추") == kf.strip_modifiers("냉장고추천") == "고" and kf.strip_modifiers("중고추천", "고추") == "중고"
   and not _gc11.split([{"keyword": "냉장고 추천"}, {"keyword": "중고추천"}])[0],
   "K1 · 뒤 끝: 메인 키워드 뒤 가장자리에 걸친 꾸밈말은 종전 그대로 뗀다('냉장고추천' 이 고추 상품의 공략 키워드가 되지 않는다 · '고추 천연' 을 놓치는 것은 선언한 한계): %s"
   % [_gc11.reason(k) for k in ("냉장고 추천", "중고추천", "고추 천연")])
#   뒷말 — 메인 키워드 뒤에 꾸밈말 · 규격 말고 다른 글자가 있으면 믿지 않는다(종전 그대로). 진짜 표지 + 뒷말의 첫 글자가 우연히 메인 키워드를 이룬 것
#     ('기모원단 후기 모음' ← 기모: '후[기|모]음' · '고추 맛집 게장' ← 집게)과 글자만으로는 가를 수 없다 — 독립 확인 1차(후속)의 재현 1.
_gt11 = kf.Gate({"name": "스텐 집게"}, "집게", TODAY)
_BACK11 = [("기모", "기모원단 후기 모음"), ("기모", "상품 후기 모음"), ("집게", "고추 맛집게장"), ("능이버섯", "발효능이버섯라면"), ("능이버섯", "발효능이버섯사리"),
           ("능이버섯", "발효능이버섯즙"), ("능이버섯", "발효능이버섯 후기"), ("능이버섯", "발효능이버섯 추석"), ("교구", "나비교구장"), ("교구", "나비 교구 장난감")]
ok(all(kf._guarded(kf._kw(k), tuple(kf.main_forms(m))) == () and kf.strip_modifiers(k, m) == kf.strip_modifiers(k) and kf.is_info_intent(k, m) == kf.is_info_intent(k)
       and kf.has_marker(k, kf._EDGE_WORDS, m) == kf.has_marker(k, kf._EDGE_WORDS) for m, k in _BACK11)
   and kf.has_marker("기모원단 후기 모음", ["후기"], "기모") and kf.has_marker("상품후기모음", ["후기"], "기모")
   and kf.is_info_intent("고추 맛집게장", "집게") and _gt11.reason("고추 맛집게장") == "low_overlap" and kf.is_info_intent("맛집게장", "집게") and kf.is_info_intent("집게 맛집", "집게")
   and _g10.reason("발효능이버섯라면") is None and _ii10("발효능이버섯라면") is True and _g10.reason("발효능이버섯즙") == "other_form",
   "K1 · 뒷말: 메인 키워드 뒤에 다른 말이 붙은 후보는 살리지 않는다 — 종전 그대로다('기모원단 후기 모음' 의 '후기' 는 표지다): %s"
   % [(m, k) for m, k in _BACK11 if kf._guarded(kf._kw(k), tuple(kf.main_forms(m))) != () or kf.strip_modifiers(k, m) != kf.strip_modifiers(k)])
#   뒤에 꾸밈말 · 규격만 붙은 것은 믿는다 — 뒤의 꾸밈말은 그대로 떼고, 뒤의 진짜 표지는 그대로 센다.
#   뒤에 규격(숫자 · 단위)만 있으면 믿는다. 꾸밈말이 붙어도 믿지 않는다(종전 그대로) — 진짜 표지 + 꾸밈말로 끝나는 뒷말과 가를 수 없다
#     ('학습지 비교 재구매' ← 교재: '비교' + '재구매' · 독립 확인 2차(후속)의 재현 A). 숫자를 뗀 뒤 비는지로 보지 않는다('나비 교구 제2철' 의 '제철' · 재현 D).
_TAIL11 = [("능이버섯", "발효능이버섯 선물세트"), ("능이버섯", "발효능이버섯 1kg 국산"), ("능이버섯", "발효능이버섯20개입 무료배송"), ("능이버섯", "발효능이버섯 효능"),
           ("교구", "나비교구 추천"), ("교구", "나비 교구 제철"), ("교구", "나비 교구 제2철"), ("교재", "학습지 비교 재구매"), ("교재", "학습지비교재 선물세트")]
ok(all(kf.strip_modifiers(k, MAIN11) == "발효능이버섯" and not kf.is_info_intent(k, MAIN11) for k in ("발효능이버섯 1kg", "발효능이버섯20개입", "발효능이버섯 1kg 2개"))
   and all(kf._guarded(kf._kw(k), tuple(kf.main_forms(m))) == () and kf.strip_modifiers(k, m) == kf.strip_modifiers(k) and kf.is_info_intent(k, m) == kf.is_info_intent(k)
           and kf.has_marker(k, kf._EDGE_WORDS, m) == kf.has_marker(k, kf._EDGE_WORDS) for m, k in _TAIL11)
   and kf.is_info_intent("발효능이버섯 효능", MAIN11) and kf.has_marker("나비교구 추천", ["비교"], "교구") and kf.has_marker("학습지 비교 재구매", ["비교"], "교재")
   and kf.has_marker("나비 교구 제2철", ["비교"], "교구") and not kf.has_marker("나비교구 2개", ["비교"], "교구"),
   "K1 · 뒷말: 메인 키워드 뒤에 규격만 있으면 믿는다 — 꾸밈말이 붙으면 종전 그대로다('학습지 비교 재구매' · '나비 교구 제2철' 의 '비교' 는 표지다): %s"
   % [(m, k) for m, k in _TAIL11 if kf._guarded(kf._kw(k), tuple(kf.main_forms(m))) != ()])
# 독립 확인 2차(후속)의 재현 B · C — ② 의 「바로 앞 글자가 남는다」는 원래 자리로 본다(같은 글자 값이 아니다) · 메인 키워드가 두 번 나오면 믿지 않는다.
_ge11 = kf.Gate({"name": "수동 제면기"}, "제면기", TODAY)
ok(kf._strip_kept("모형산국산") == [0, 1, 2] and kf._strip_plain("모형산국산") == "모형산"
   and all(kf._guarded(kf._kw(k), ("능이버섯",)) == () and _ii10(k) is True and kf.is_info_intent(k, MAIN11) for k in ("모형산 국산 효능이버섯", "모형산 수제 효능이버섯", "산 국산 효능이버섯"))
   and kf._guarded("수동제면기국수제면기", ("제면기",)) == () and _ge11.reason("수동 제면기 국수 제면기") is None and _ge11.reason("국수 제면기") is None
   and kf._guarded("발효능이버섯능이버섯", ("능이버섯",)) == (),
   "K1 · 재현 B · C: 걸친 낱말 바로 앞 글자는 원래 자리가 남아야 한다('모형산 국산 효능이버섯' 은 '국산' 의 '산' 이 떨어진다) · 메인 키워드가 두 번 나오면 믿지 않는다: %s"
   % [_ge11.reason(k) for k in ("수동 제면기 국수 제면기", "국수 제면기")])
# ④(뒤 끝을 넘는 사전 낱말)는 ③(뒤는 규격뿐)에 들어 있다 — 규격은 숫자로 시작하고 사전 낱말에는 숫자가 없다. 사전에 숫자 든 낱말을 넣으면 이 줄이 깨진다.
ok(all(not any(c_.isdigit() for c_ in w_) for w_ in kf._EDGE_WORDS) and kf._guarded("냉장고추천", ("고추",)) == () and kf._guarded("발효능이버섯1kg", ("능이버섯",)) == ((2, 6),),
   "K1 · 뒤 끝: 사전 낱말에 숫자가 없다 — 뒤가 규격뿐이면 뒤 끝을 넘는 사전 낱말이 있을 수 없다")
# 붙은 말 검사는 믿는 자리에서 앞뒤를 가른다 — 앞말을 뗀 뒤 새로 생긴 같은 글자('능이수제버섯' → '능이버섯')를 고르지 않는다(재현 C 와 같은 갈래).
ok(kf._guarded(kf._kw("능이수제버섯 발효능이버섯"), ("능이버섯",)) == ((8, 12),) and kf._attached_sides("능이수제버섯 발효능이버섯", MAIN11) == [("능이버섯발효", False)],
   "K1-c: 붙은 말은 믿는 메인 키워드 자리의 앞뒤다: %s" % kf._attached_sides("능이수제버섯 발효능이버섯", MAIN11))
# _strip_kept 는 _strip_plain 과 같은 글자를 남긴다(자리만 함께 돌려준다).
_sk11 = [a_ + b_ + c_ for a_ in ["", "모형산", "생선", "2", "효", "수", "선"] for b_ in ["", "국산", "1kg", "선물세트", "수제", "물", "제2철", "능이버섯"] for c_ in ["", "세트", "산", "20개입", "효능", "철"]]
ok(all("".join(t_[p_] for p_ in kf._strip_kept(t_)) == kf._strip_plain(t_) for t_ in _sk11) and len(_sk11) > 300,
   "K1 · 자리 떼기: _strip_kept 가 남기는 글자는 _strip_plain 과 같다: %s" % [t_ for t_ in _sk11 if "".join(t_[p_] for p_ in kf._strip_kept(t_)) != kf._strip_plain(t_)][:5])
#   뒤 끝 + 앞 가장자리 — 같은 꾸밈말이 메인 키워드 앞뒤에 함께 걸치면(재현 2 · '풍[선|물]총풍[선|물]놀이') 믿지 않는다 = 둘 다 종전대로 뗀다.
#     종전에 빠지던 다른 형태('…라면')가 메인 키워드가 부서진 탓에 통과하지 않는다. 믿는 자리의 메인 키워드는 어떤 떼기도 건드리지 않는다.
_gp11 = kf.Gate({"name": "물총풍선"}, "물총풍선", TODAY)
ok(kf.strip_modifiers("풍선 물총풍선 물놀이 라면", "물총풍선") == kf.strip_modifiers("풍선 물총풍선 물놀이 라면") == "풍총풍놀이라면"
   and _gp11.reason("풍선 물총풍선 물놀이 라면") == "low_overlap" and _gp11.reason("물총풍선 라면") == "other_form"
   and kf.strip_modifiers("풍선 물총풍선", "물총풍선") == "풍선물총풍선" and kf._attached_sides("풍선 물총풍선 2개", "물총풍선") == [("풍선", False)]
   and kf._guarded("생선물귀신선물", ("물귀신",)) == () and kf.strip_modifiers("생선물귀신선물", "물귀신") == kf.strip_modifiers("생선물귀신선물") == "생귀신"
   and kf._guarded("생선물귀신", ("물귀신",)) == ((2, 5),) and kf.strip_modifiers("생선물귀신 2개", "물귀신") == "생선물귀신"
   and kf.strip_modifiers("생신 선물세트", "선물세트") == "생신선물세트" and kf.strip_modifiers("생신 선물세트") == "생신"
   and kf._attached_sides("생신 선물세트", "선물세트") == [("생신", False)] and kf._attached_sides("생선 물다이어트", "물다이어트") == [("생선", False)],
   "K1 · 뒤 끝: 사전 낱말이 메인 키워드의 뒤 끝을 넘어가면 믿지 않는다 — 메인 키워드가 부서져 다른 형태 검사를 건너뛰는 일이 없다: %s / %s"
   % (kf.strip_modifiers("풍선 물총풍선 물놀이 라면", "물총풍선"), _gp11.reason("풍선 물총풍선 물놀이 라면")))
#   길이 — 메인 키워드가 사전 낱말보다 짧으면 사전 낱말이 낱말이다 · 사전 낱말이 메인 키워드보다 뒤에서 시작해도 그렇다('호두 부작용' ← 두부).
#     앞 가장자리에 걸친 사전 낱말이 여럿이면 **모두** 그래야 한다 — '냄비 보관방법랑'(← 법랑)은 '방법' 은 짧아도 '보관방법' 이 메인 키워드보다 길다.
ok(kf.is_info_intent("호두 부작용", "두부") and kf.is_info_intent("참깨 만들기름", "기름") and not kf.is_info_intent("참깨 만들기름", "들기름")
   and not kf.has_marker("도자기 방법랑", ["방법"], "법랑") and kf.has_marker("냄비 보관방법랑", ["방법"], "법랑") and kf.is_info_intent("냄비 보관방법랑", "법랑")
   and kf._guarded("냄비보관방법랑", ("법랑",)) == (),
   "K1 · 길이: 메인 키워드가 표지보다 짧으면 표지를 낱말로 본다(같으면 메인 키워드)")
#   앞말 — 걸친 사전 낱말 바로 앞에 앞말 글자가 없으면(앞말이 '효' 한 글자) 종전 그대로다 — 꾸밈말 · 숫자를 덧붙여도 같다. 앞 글자가 꾸밈말의 일부여도 같다.
ONE11 = ["효능이버섯", "국산 효능이버섯", "효능이버섯 1kg", "수제 냉동 효능이버섯", "2 효능이버섯", "발 수제 효능이버섯", "발 국산 효능이버섯 1kg"]
ok(all(kf.is_info_intent(k, MAIN11) and _ii10(k) is True for k in ONE11)
   and kf.strip_modifiers("국산효능이버섯", MAIN11) == kf.strip_modifiers("효능이버섯", MAIN11) == "이버섯",
   "K1 · 앞말: 앞말이 한 글자면('효' + 능이버섯) 종전 그대로 — 꾸밈말을 덧붙여도 결과가 같다: %s" % [(k, _ii10(k)) for k in ONE11])
# 꾸밈말 떼기 — 메인 키워드를 주면(후보를 뗄 때) 「앞말 + 메인 키워드」 꼴 후보의 앞 가장자리에 걸친 꾸밈말 글자는 떼지 않는다. 주지 않으면 종전 그대로.
#   자리는 받은 열쇠 그대로에서 본다 — 떼어 낸 뒤 새로 맞닿아 생긴 글자('생선 수제 물회' → '생선물회' 의 '선물')는 종전 그대로 뗀다(재현 3 · 선언한 한계).
_gm11 = kf.Gate({"name": "포항 물회 밀키트"}, "물회", TODAY)
ok(kf.strip_modifiers("발효능이버섯") == "발이버섯" and kf.strip_modifiers("발효능이버섯", MAIN11) == "발효능이버섯"
   and kf.strip_modifiers("국산 발효 능이버섯 1kg", MAIN11) == "발효능이버섯" and kf.strip_modifiers("국산 발효 능이버섯 1kg 선물세트", MAIN11) == "발이버섯"
   and kf.strip_modifiers("신선물회", "물회") == "물회" and kf.strip_modifiers("생선 물회", "물회") == "생선물회" and kf.strip_modifiers("생선물회") == "생회"
   and _gm11.reason("생선 물회") is None and _gm11.reason("신선 물회") is None and _gm11.reason("생선물회 2개") is None and kf.strip_modifiers("생선물회 추천", "물회") == kf.strip_modifiers("생선물회 추천") == "생회"
   and all(kf.strip_modifiers(k, "물회") == kf.strip_modifiers(k) == "생회" and _gm11.reason(k) == "low_overlap" for k in ("생선 수제 물회", "생선2개물회", "생선 국산 1kg 물회"))
   and kf.strip_modifiers("생선 물회 2개", "물회") == "생선물회",
   "K1: 후보를 뗄 때 메인 키워드 앞 가장자리에 걸친 꾸밈말('발[효|능]이버섯' · '생[선|물]회' · '신[선|물]회')은 떼지 않는다 — 걸치지 않은 꾸밈말은 그대로 뗀다")
# K1-c — 살린 후보(「앞말 + 메인 키워드」 꼴)도 나머지 검사를 그대로 받는다 — 앞말이 붙은 말 검사로 간다(종전에는 메인 키워드가 부서져 이 검사를 건너뛰었다).
_gj11 = kf.Gate({"name": "제육볶음 밀키트"}, "제육볶음", TODAY)
ok(kf._attached_sides("발효능이버섯", MAIN11) == [("발효", False)] and kf._attached_sides("국산 발효 능이버섯 1kg", MAIN11) == [("발효", False)]
   and kf._attached_sides("발효능이버섯 2개", MAIN11) == [("발효", False)] and kf._attached_sides("배추 천일염 20kg", "천일염") == [("배추", False)]
   and kf._guarded("국수제육볶음", ("제육볶음",)) == ((2, 6),) and [_gj11.reason(k) for k in ("국수 제육볶음", "칼국수제육볶음 2인분", "국수 제육 볶음 1kg")] == ["other_form"] * 3
   and [_g10.reason(k) for k in ("능이버섯 라면", "능이버섯 사리")] == ["other_form"] * 2,
   "K1-c: 살린 후보의 앞말이 다른 형태면(면 이름 '국수' + 제육볶음 · '수제' 가 걸쳐 보인다) 그 사유로 빠진다 — 붙은 말을 그대로 본다: %s"
   % [_gj11.reason(k) for k in ("국수 제육볶음", "칼국수제육볶음 2인분", "국수 제육 볶음 1kg")])
_gv11 = kf.Gate({"name": "자연산 능이 버섯 건조", "tags": ["능이", "건버섯"]}, MAIN11, TODAY)
ok(_gv11.reason("발효능이버섯") is None and _gv11.reason("건조 능이버섯") is None and _gv11.reason("송이버섯") == "other_variety",
   "K1-c: 메인 키워드를 품은 말은 「같은 종류의 다른 상품」 판정을 받지 않는다 — 걸친 꾸밈말을 떼어 메인 키워드가 부서지던 것을 막았다: %s"
   % [_gv11.reason(k) for k in ("발효능이버섯", "건조 능이버섯", "송이버섯")])
# K1-d — 꾸밈말 떼기 · 표지 찾기는 메인 키워드를 주지 않으면 종전과 한 글자도 다르지 않고, 주더라도 **받은 열쇠 그대로에** 메인 키워드 앞 가장자리에 걸친
#   사전 낱말이 없으면 같다(떼어 낸 뒤의 꼴은 보지 않는다). 달라진 후보는 「앞말 + 메인 키워드 (+ 규격)」 꼴(메인 키워드는 한 번만)이고 뗀 꼴에 메인 키워드가 성하다.


def _legacy_strip11(k):
    s_ = kf._UNIT_RX.sub("", kf._kw(k))
    for m_ in sorted(kf.GENERIC_MODIFIERS, key=len, reverse=True):
        s_ = s_.replace(m_, "")
    return s_


def _edge_possible11(k, main):
    # 받은 열쇠 그대로에서 사전 낱말 하나가 메인 키워드 자리의 앞 가장자리에 걸쳐 있는가 — 구현(_guarded)을 부르지 않고 따로 센다(조건은 「걸쳤다」 하나뿐 · 구현보다 넓다).
    t_ = kf._kw(k)
    words_ = [kf._kw(w_) for w_ in list(kf.GENERIC_MODIFIERS) + list(kf.INFO_INTENT_WORDS) + list(kf.INFO_MARKERS)]
    for m_ in [x_ for x_ in (_legacy_strip11(main) or kf._kw(main),) if len(x_) >= 2]:
        for a_ in range(1, len(t_)):
            if t_.startswith(m_, a_) and any(t_.startswith(w_, i_) and i_ + len(w_) > a_ for w_ in words_ for i_ in range(a_)):
                return True
    return False


def _legacy_marks11(k):
    t_ = kf._kw(k)
    return [w_ for w_ in kf._EDGE_WORDS if w_ in t_]


_NOT_MEANING11 = ("따뜻", "뜨뜻", "뜻깊", "뜻밖")   # 명세(④) 그대로 따로 적는다


def _all_inside11(k, w, main):
    # 표지 w 가 받은 열쇠에 놓인 자리가 **모두** 보호 자리(메인 키워드 — 적은 그대로 · 뗀 꼴, 두 글자 이상 · 「뜻」이 아닌 말) 안에 통째로 드는가(③ ④ · 구현을 부르지 않고 따로 센다)
    t_ = kf._kw(k)
    forms_ = ([f_ for f_ in dict.fromkeys([kf._kw(main), _legacy_strip11(main) or kf._kw(main)]) if len(f_) >= 2] if main else []) + list(_NOT_MEANING11)
    prot_ = [(a_, a_ + len(f_)) for f_ in forms_ for a_ in range(len(t_)) if t_.startswith(f_, a_)]
    occ_ = [(i_, i_ + len(w)) for i_ in range(len(t_)) if t_.startswith(w, i_)]
    return bool(occ_) and all(any(a_ <= i_ and j_ <= b_ for a_, b_ in prot_) for i_, j_ in occ_)


_PARTS11 = ["발효", "나비", "생선", "신선", "고추", "냉장고", "최고", "선물", "세트", "추천", "효능", "효", "선", "국산", "수제", "1kg", "20cm", "라면", "후기", "비교",
            "가격", "구매", "배추", "천연", "손", "질", "만들", "기", "보관", "법", "맛", "집", "브랜", "드", "레시", "피", "인", "기름", "베스", "트",
            "풍선", "모음", "음", "장", "수", "제", "2개", "종류", "차"]
_MAINS11 = ["능이버섯", "물회", "고추", "교구", "천일염", "기저귀", "들기름", "국산 능이버섯 1kg", "선물세트", "집게", "트레이", "기모", "물총풍선", "류마티스", "제육볶음"]
_n11, _bad11, _hit11 = 0, [], 0
for _m11 in _MAINS11:
    _mk11 = kf._kw(_m11)
    _core11 = _legacy_strip11(_m11) or _mk11
    for _a11 in [""] + _PARTS11:
        for _b11 in [""] + _PARTS11:
            for _c11 in (_a11 + _b11 + _core11, _a11 + _core11 + _b11, _core11 + _a11 + _b11, _a11 + _b11):
                if not _c11:
                    continue
                _n11 += 1
                _t11 = kf._kw(_c11)
                _lm0 = _legacy_marks11(_c11)
                _no11 = [w_ for w_ in kf._EDGE_WORDS if w_ not in _t11]
                _ln11 = [w_ for w_ in _lm0 if not _all_inside11(_c11, w_, None)]
                if kf.strip_modifiers(_c11) != _legacy_strip11(_c11) or [w_ for w_ in _lm0 if kf.has_marker(_c11, [w_])] != _ln11 or kf.has_marker(_c11, _no11):
                    _bad11.append(("주지 않음", _m11, _c11))
                # 보호 자리 안에만 놓인 표지는 세지 않는다(③ ④) — 그런 표지를 셌으면 잘못, 그 밖의 달라짐은 아래 「앞말 + 메인 키워드」 꼴 규칙의 몫이다.
                _in11 = [w_ for w_ in _lm0 if _all_inside11(_c11, w_, _m11)]
                if any(kf.has_marker(_c11, [w_], _m11) for w_ in _in11):
                    _bad11.append(("보호 자리 안 표지를 셈", _m11, _c11))
                _lm11 = [w_ for w_ in _lm0 if w_ not in _in11]
                _s11 = kf.strip_modifiers(_c11, _m11)
                _k11 = [w_ for w_ in _lm11 if kf.has_marker(_c11, [w_], _m11)]
                if kf.has_marker(_c11, _no11, _m11):
                    _bad11.append(("없던 표지가 생김", _m11, _c11))
                if _s11 != _legacy_strip11(_c11) or _k11 != _lm11:
                    _hit11 += 1
                    if not _edge_possible11(_c11, _m11):
                        _bad11.append(("걸친 것 없이 달라짐", _m11, _c11))
                    if sum(_t11.startswith(_core11, x_) for x_ in range(len(_t11))) != 1 or not any(
                            _t11.startswith(_core11, a_) and not kf._UNIT_RX.sub("", _t11[a_ + len(_core11):]) and _s11 == _legacy_strip11(_t11[:a_]) + _core11
                            for a_ in range(1, len(_t11))):
                        _bad11.append(("앞말 + 메인 키워드 꼴이 아닌데 달라짐", _m11, _c11, _s11))
ok(not _bad11 and _n11 > 25000 and 20 < _hit11 < _n11 // 20,  # (보호 자리 안 표지만 빠진 것은 _hit11 에 세지 않는다 — 위에서 따로 봤다)
   "K1-d: 메인 키워드를 주지 않으면 종전과 같고, 주더라도 받은 열쇠에 앞 가장자리에 걸친 사전 낱말이 없으면 같다 · 달라진 것은 모두 「앞말 + 메인 키워드」 꼴이다"
   "(%d 후보 가운데 %d 개만 달라짐): %s" % (_n11, _hit11, _bad11[:5]))
# 선언한 한계(K1) — 아래는 종전 그대로 정보 탐색어 · 탈락이다. 이 줄이 깨지면 작업 문서의 「이번에 하지 않는 것」도 함께 고친다.
_gs11 = kf.Gate({"name": "아기 유모차 이불"}, "유모차이불", TODAY)
_gb11 = kf.Gate({"name": "유모차 이불 극세사"}, "이불", TODAY)
_gw11 = kf.Gate({"name": "따뜻한 극세사 이불"}, "극세사이불", TODAY)
_gk11 = kf.Gate({"name": "능이버섯 500g"}, "건조능이버섯", TODAY)


def _ii11(g_, k):
    p_, e_ = g_.split([{"keyword": k}])
    return bool(p_[0].get("infoIntent")) if p_ else e_[0]["reason"]


ok(_ii11(_gb11, "차이불") is True and _ii11(_gk11, "발효능이버섯") is True
   and _ii11(_gb11, "유모차 이불") is False and _ii11(_gb11, "극세사 이불") is False,
   "K1 · 선언한 한계: 앞말 한 글자('차' + 이불) · 메인 키워드 아닌 낱말끼리 걸친 표지(메인 '건조능이버섯' 의 '발효능이버섯')는 종전 그대로 정보 탐색어다: %s"
   % [_ii11(_gb11, "차이불"), _ii11(_gk11, "발효능이버섯"), _ii11(_gb11, "유모차 이불"), _ii11(_gb11, "극세사 이불")])
# K3 · K4(2026-12-15 · 후속 2 · 대표 「추천대로」) — 위 한계였던 둘을 고쳤다.
#   K3 메인 키워드 안에 통째로 든 정보 탐색어 표지('유모차이불' 의 '차이' · '다이어트도시락' 의 '다이어트')는 표지로 치지 않는다 — 메인 키워드는 이 모듈이 확실히 아는 낱말이다.
#      메인 키워드는 적은 그대로의 열쇠와 꾸밈말을 뗀 꼴 둘 다 본다('만들기키트' 는 뗀 꼴이 '키트' 라 적은 그대로에서 '만들기' 를 가린다). 몇 번 나오든 모두 · 메인 키워드 밖에 다시 나온 표지는 센다.
#   K4 「뜻(의미)」이 아닌 말 속의 '뜻'('따뜻한' · '뜨뜻한' · '뜻깊은' · '뜻밖') 은 표지로 치지 않는다 — 메인 키워드를 주지 않아도.
#   세는 곳(has_marker)과 떼는 곳(붙은 말 · 같은 종류의 다른 상품 검사)이 같은 자리를 본다 — 떼는 곳이 메인 키워드 안의 표지를 떼면 메인 키워드가 부서져 붙은 말 검사를 건너뛴다.
_gd12 = kf.Gate({"name": "닭가슴살 다이어트 도시락 7팩"}, "다이어트도시락", TODAY)
_gm12 = kf.Gate({"name": "비누 만들기 키트"}, "만들기키트", TODAY)
ok([_ii11(_gs11, k) for k in ("유모차이불 세트", "유모차이불세트", "방한 유모차이불", "유모차이불 차이", "유모차 이불 차이점")] == [False, False, False, True, True]
   and [_ii11(_gd12, k) for k in ("저염 다이어트도시락", "다이어트도시락 세트", "다이어트도시락 만들기", "다이어트도시락 다이어트")] == [False, False, True, True]
   and [_ii11(_gm12, k) for k in ("비누 만들기키트", "만들기키트 세트", "비누 만들기 키트 레시피")] == [False, False, True],
   "K3: 메인 키워드 안에 통째로 든 표지는 세지 않는다 · 메인 키워드 밖에 다시 나온 표지는 센다: %s"
   % [[_ii11(_gs11, k) for k in ("유모차이불 세트", "유모차이불세트", "방한 유모차이불", "유모차이불 차이", "유모차 이불 차이점")],
      [_ii11(_gd12, k) for k in ("저염 다이어트도시락", "다이어트도시락 세트", "다이어트도시락 만들기", "다이어트도시락 다이어트")],
      [_ii11(_gm12, k) for k in ("비누 만들기키트", "만들기키트 세트", "비누 만들기 키트 레시피")]])
ok(kf.is_info_intent("유모차이불 세트") and kf.is_info_intent("다이어트도시락") and not kf.is_info_intent("다이어트도시락", "다이어트도시락")
   and kf.is_info_intent("유모차 이불 세트", "유모차이불") is False and kf.is_info_intent("유모차이 불", "유모차이불") is False,
   "K3: 메인 키워드를 주지 않으면 종전 그대로(글자 겹침) · 공백은 근거로 쓰지 않는다(띄어 적든 붙여 적든 같은 결과)")
ok([_gd12.reason(k) for k in ("다이어트도시락 라면", "다이어트도시락우동", "저염 다이어트도시락")] == ["other_form", "other_form", None]
   and kf._attached_sides("저염 다이어트도시락", "다이어트도시락") == [("저염", False)]
   and kf._attached_sides("다이어트도시락 다이어트 라면", "다이어트도시락") == [("라면", True)],
   "K3: 떼는 곳도 같은 자리를 본다 — 메인 키워드 안의 '다이어트' 는 떼지 않아 붙은 말 검사를 받는다(면 이름이 붙으면 다른 형태) · 밖의 '다이어트' 는 종전대로 뗀다: %s"
   % [[_gd12.reason(k) for k in ("다이어트도시락 라면", "다이어트도시락우동", "저염 다이어트도시락")],
      kf._attached_sides("저염 다이어트도시락", "다이어트도시락"), kf._attached_sides("다이어트도시락 다이어트 라면", "다이어트도시락")])
ok([kf.is_info_intent(k) for k in ("따뜻한 이불", "따뜻한이불", "뜨뜻한 방석", "뜻깊은 선물", "뜻밖의 선물", "사자성어 뜻", "이름 뜻풀이", "따뜻한 이불 뜻", "뜻 따뜻한")]
   == [False, False, False, False, False, True, True, True, True]
   and [_ii11(_gw11, k) for k in ("따뜻한 극세사이불", "따뜻한 이불", "극세사이불 뜻")] == [False, False, True]
   and _gw11.reason("따뜻한 이불") is None and _gw11.reason("따뜻한 차렵이불") == "other_variety",
   "K4: 「뜻」이 아닌 말 속의 '뜻' 은 세지 않는다(메인 키워드와 상관없이) · 같은 종류의 다른 상품 검사도 '따뜻한' 을 '따한' 으로 부수지 않는다(붙은 말이 상품명에 있으면 통과): %s"
   % [[kf.is_info_intent(k) for k in ("따뜻한 이불", "따뜻한이불", "뜨뜻한 방석", "뜻깊은 선물", "뜻밖의 선물", "사자성어 뜻", "이름 뜻풀이", "따뜻한 이불 뜻", "뜻 따뜻한")],
      [_ii11(_gw11, k) for k in ("따뜻한 극세사이불", "따뜻한 이불", "극세사이불 뜻")], _gw11.reason("따뜻한 이불"), _gw11.reason("따뜻한 차렵이불")])
def _di12(x, main=None):
    """정보 탐색어 떼기(보호 자리는 x 에서) — 떼는 곳이 쓰는 _drop_words 를 정보 탐색어 사전으로 부른다."""
    return kf._drop_words(x, sorted(kf.INFO_INTENT_WORDS, key=len, reverse=True), main)


ok(_di12("저염다이어트도시락만들기", "다이어트도시락") == "저염다이어트도시락" and _di12("따뜻한뜻레시피") == "따뜻한"
   and all(_di12(x) == x.replace("만드는법", "").replace("레시피", "").replace("만들기", "").replace("뜻", "")
           for x in ("만드는법레시피", "뜻뜻", "레시피뜻만들기", "만들기만드는법")),
   "K3 · K4: 떼기 — 보호 자리 안은 두고 나머지는 종전 차례(긴 것부터 · 왼쪽부터)대로 뗀다 · 보호 자리가 없으면 종전과 같다")
ok(not kf.has_marker("발효능이버섯", ["이버"], "능이버섯") and kf.has_marker("발효능이버섯", ["이버"]) and kf.has_marker("발효능이버섯", ["발효"], "능이버섯")
   and not kf.has_marker("능이버섯 1kg", ["이버", "버섯"], "능이버섯") and kf.has_marker("능이버섯 1kg", ["kg"], "능이버섯"),
   "K3: 보호 자리는 받은 열쇠 전체의 자리로 본다 — 믿는 메인 키워드 토막 안의 표지도 그 토막의 원래 자리로 견준다")
ok(not kf.is_info_intent("저염 다이어트도시락", "국산 다이어트도시락") and kf.is_info_intent("저염 다이어트도시락")
   and _di12("유모차이불", "유모차") == "유모불" and _di12("유모차이불", "유모차이불") == "유모차이불"
   and kf.is_info_intent("이름 뜻", "뜻") is True and kf.is_info_intent("유모차이불", "차") is True,
   "K3: 보호 자리 — 꾸밈말을 뗀 메인 키워드 꼴도 본다 · 메인 키워드 끝을 한 글자라도 넘는 표지는 보호하지 않는다 · 한 글자 메인 키워드는 보호하지 않는다")
# 독립 확인 1차(후속 2) — A3 메인 키워드 안의 시즌어 · A4 떼고 나서 붙어 생긴 메인 키워드 자리. 붙은 말 검사에서 메인 키워드가 부서지지 않는다.
_gx12 = kf.Gate({"name": "합성 성탄 다이어트도시락"}, "성탄 다이어트도시락", TODAY)
_gy12 = kf.Gate({"name": "합성 유모차 이불"}, "유모차이불", TODAY)
ok([_gx12.reason(k) for k in ("성탄 다이어트도시락 라면", "유아 성탄 다이어트도시락", "저염 성탄 다이어트도시락")] == ["other_form", "other_variety", None]
   and kf._attached_sides("성탄 다이어트도시락 라면", "성탄 다이어트도시락") == [("라면", True)]
   and kf._attached_sides("성탄 다이어트도시락 라면", "다이어트도시락") == [("라면", True)],
   "A3: 메인 키워드 안의 시즌어('성탄')도 붙은 말 검사에서 떼지 않는다 — 면 이름 · 먹는 대상이 붙으면 빠진다: %s"
   % [_gx12.reason(k) for k in ("성탄 다이어트도시락 라면", "유아 성탄 다이어트도시락", "저염 성탄 다이어트도시락")])
ok([_gy12.reason(k) for k in ("반려견 유모차 프리미엄 이불", "고양이 유모차 선물 이불", "방한 유모차 프리미엄 이불")] == ["other_variety", "other_variety", None]
   and kf._attached_sides("반려견 유모차 프리미엄 이불", "유모차이불") == [("반려견", False)]
   and not kf._protected(kf._kw("반려견 유모차 프리미엄 이불"), "유모차이불") and not kf.is_info_intent("반려견 유모차 프리미엄 이불", "유모차이불"),
   "A4: 붙은 말 검사는 꾸밈말을 뗀 꼴에서 찾은 메인 키워드 자리를 보호한다(받은 열쇠에는 보호 자리가 없다 · 세는 곳은 받은 열쇠 그대로) — 다른 대상이 붙으면 빠진다: %s"
   % [_gy12.reason(k) for k in ("반려견 유모차 프리미엄 이불", "고양이 유모차 선물 이불", "방한 유모차 프리미엄 이불")])
ok(kf._drop_words("크리스마스트리성탄", ["크리스마스", "성탄"], "크리스마스트리") == "크리스마스트리" and kf._drop_words("성탄크리스마스", ["크리스마스", "성탄"]) == "",
   "A3: 시즌어 떼기도 보호 자리 안은 두고 나머지는 종전 차례대로 뗀다")
# 독립 확인 2차(후속 2) A4 — 떼는 곳의 「뜻」이 아닌 말 자리는 세는 곳과 같이 받은 열쇠에서 정하고, 시즌어 · 정보 탐색어를 떼기 전에 한 번만 정한다.
#   꾸밈말 · 시즌어를 떼고 나서 새로 붙은 '따뜻' · '뜻깊' 은 보호하지 않는다 — 두 방향 모두 고치기 전과 같다.
_D12 = date(2026, 12, 15)
_gv12 = kf.Gate({"name": "합성 겨울 극세사이불 따뜻한"}, "겨울극세사이불", _D12)
_gc12 = kf.Gate({"name": "합성 기념 감사카드 깊은"}, "기념감사카드", _D12)
_A4B12 = [kf.is_other_variety(k, {"name": n}, m, kf.core_anchors({"name": n}, m))
          for n, m, k in (("합성 겨울 극세사이불 따뜻한", "겨울극세사이불", "따 성탄 뜻한 극세사이불"), ("합성 겨울 극세사이불 따뜻한", "겨울극세사이불", "따 수제 뜻한 극세사이불"),
                          ("합성 기념 감사카드 깊은", "기념감사카드", "뜻 졸업 깊은 감사카드"), ("합성 기념 감사카드 깊은", "기념감사카드", "뜻 수제 깊은 감사카드"),
                          ("합성 겨울 극세사이불 따뜻한", "겨울극세사이불", "따뜻한 극세사이불"), ("합성 기념 감사카드 깊은", "기념감사카드", "뜻깊은 감사카드"))]
ok(_A4B12 == [True, True, False, False, False, True]
   and [_gv12.reason(k) for k in ("따 성탄 뜻한 극세사이불", "따 수제 뜻한 극세사이불", "따뜻한 극세사이불")] == ["other_variety", "other_variety", None]
   and [_gc12.reason(k) for k in ("뜻 졸업 깊은 감사카드", "뜻 수제 깊은 감사카드", "뜻깊은 감사카드")] == [None, None, "other_variety"]
   and [kf.is_info_intent(k, m) for m, k in (("겨울극세사이불", "따 성탄 뜻한 극세사이불"), ("기념감사카드", "뜻 졸업 깊은 감사카드"),
                                              ("겨울극세사이불", "따뜻한 극세사이불"), ("기념감사카드", "뜻깊은 감사카드"))] == [True, True, False, False],
   "A4(2차): 같은 종류의 다른 상품 검사 — 시즌어 · 꾸밈말을 떼고 새로 붙은 '따뜻' 은 보호하지 않아 종전대로 '뜻' 을 떼고 다른 종류로 빠진다 · "
   "새로 붙은 '뜻깊' 도 보호하지 않아 '뜻' 을 떼고 정보 탐색어로 남는다 · 받은 열쇠에 그대로 있는 '따뜻한' · '뜻깊은' 은 보호한다('뜻깊은' 은 상품명에 없어 다른 종류): %s / %s / %s"
   % (_A4B12, [_gv12.reason(k) for k in ("따 성탄 뜻한 극세사이불", "따 수제 뜻한 극세사이불", "따뜻한 극세사이불")],
      [_gc12.reason(k) for k in ("뜻 졸업 깊은 감사카드", "뜻 수제 깊은 감사카드", "뜻깊은 감사카드")]))
ok(kf._attached_sides("따 성탄 뜻한 극세사이불", "극세사이불") == [("따한", False)] and kf._attached_sides("따 수제 뜻한 극세사이불", "극세사이불") == [("따한", False)]
   and kf._attached_sides("따뜻한 성탄 극세사이불", "극세사이불") == [("따뜻한", False)] and kf._attached_sides("성탄 따뜻한 극세사이불", "극세사이불") == [("따뜻한", False)]
   and kf._attached_sides("성탄 다이어트도시락 라면", "성탄 다이어트도시락") == [("라면", True)],
   "A4(2차): 붙은 말 검사 — 「뜻」이 아닌 말 자리는 받은 열쇠에서 · 메인 키워드 자리는 꾸밈말을 뗀 꼴에서, 둘 다 시즌어를 떼기 전에 정한다: %s"
   % [kf._attached_sides(k, "극세사이불") for k in ("따 성탄 뜻한 극세사이불", "따 수제 뜻한 극세사이불", "따뜻한 성탄 극세사이불", "성탄 따뜻한 극세사이불")])
ok(kf._drop_words("따성탄뜻한", ["성탄", "뜻"], keep=kf._nm_spans("따성탄뜻한")) == "따한" and kf._drop_words("따뜻성탄뜻", ["성탄", "뜻"], keep=kf._nm_spans("따뜻성탄뜻")) == "따뜻"
   and kf._drop_words("따뜻한", ["뜻"], keep=[(0, 2)], at=[5, 6, 7]) == "따한" and kf._drop_words("따뜻한", ["뜻"], keep=[(5, 7)], at=[5, 6, 7]) == "따뜻한"
   and kf._drop_words("따뜻한", ["뜻"], keep=[(5, 7)], at=[5, 9, 10]) == "따한" and kf._drop_words("뜻뜻", ["뜻"], keep=[]) == "",
   "A4(2차): 떼기 — 보호 자리는 받은 자리(at)로 견주고 처음에 한 번만 정한다 · 떼고 나서 붙은 글자는 보호 자리가 아니다")
ok(kf._drop_season_info("만성탄들기", [], None) == "" and kf._drop_season_info("따뜻만성탄들기", kf._nm_spans("따뜻만성탄들기"), None) == "따뜻"
   and kf._strip_at(kf._kw("발효능이버섯 20개입"), "능이버섯") == [0, 1, 2, 3, 4, 5],
   "A4(2차): 시즌어를 먼저 떼고 정보 탐색어를 뗀다(종전 차례 — 시즌어를 떼고 붙어 생긴 '만들기' 도 뗀다) · 믿는 메인 키워드 토막의 자리도 받은 열쇠 자리다")
_SA12 = [(a_ + b_ + c_, m_) for a_ in ["", "모형산", "생선", "2", "효", "발효", "따", "성탄"] for b_ in ["", "국산", "1kg", "선물세트", "수제", "물", "능이버섯", "뜻"]
         for c_ in ["", "세트", "산", "20개입", "효능", "한"] for m_ in (None, "능이버섯", "선물세트", "물총풍선", "국산 능이버섯 1kg")]
ok(all("".join(kf._kw(k_)[p_] for p_ in kf._strip_at(kf._kw(k_), m_)) == kf.strip_modifiers(k_, m_) for k_, m_ in _SA12) and len(_SA12) > 1500,
   "A4(2차): _strip_at 이 남기는 글자는 strip_modifiers 와 같다(자리만 함께 돌려준다): %s"
   % [(k_, m_) for k_, m_ in _SA12 if "".join(kf._kw(k_)[p_] for p_ in kf._strip_at(kf._kw(k_), m_)) != kf.strip_modifiers(k_, m_)][:5])
# 선언한 한계(K3) — 글자로만 찾으므로 낱말 사이에 걸쳐 우연히 메인 키워드 글자가 생기면 그 안의 표지도 세지 않는다('가격 차이 나는' ← 메인 '차이나').
ok(kf.is_info_intent("가격 차이 나는", "차이나") is False and kf.is_info_intent("가격 차이 나는") is True,
   "K3 · 선언한 한계: 낱말 사이에 걸쳐 우연히 생긴 메인 키워드 글자 안의 표지는 세지 않는다")
# 선언한 한계(거울) — 진짜 표지 + 「메인 키워드에서 첫 글자를 뗀 나머지」가 그 자체로 낱말이고 뒤에 다른 말이 없으면('차 종류 마티스' ← 류마티스) 글자만으로는 가를 수 없다.
ok(not kf.has_marker("차 종류 마티스", ["종류"], "류마티스") and kf.has_marker("차 종류 마티스", ["종류"]) and kf.has_marker("차 종류 마티스 가방", ["종류"], "류마티스"),
   "K1 · 선언한 한계(거울): 표지의 끝 글자 + 뒷말이 통째로 메인 키워드를 이루고 뒤에 다른 말이 없으면 표지를 세지 않는다")
ok(kf.GATE_VERSION >= 6, "K3 · K4: 판정 판본 6")

# ── K2(2026-12-15 · 후속) — 문장에서 열쇠 찾기. 영문 낱말은 통째로 견준다(10차 결과 ③ — 탈락어 'ml' · 'ab' 가 'HTML' · 'TABLET' 안에서 걸렸다) ──
_TEXTS11 = ["HTML 강의", "합성 냄비 패딩 ＡＢ를 권합니다", "500㎖ 용량", "가" + chr(0x3000) + "나\t다\n라", "ＡＢ형  ab", "İstanbul ΑΣ Β", "", "  ", "ﬁne ａｂ"]
ok(all(kf.key_text(t)[0] == kf.kw_key(t) and len(kf.key_text(t)[1]) == len(kf.kw_key(t)) for t in _TEXTS11),
   "K2: 문장의 열쇠 글자열(key_text)은 kw_key 와 같다 — 글자마다 「앞에 공백이 있었는가」만 덧붙는다: %s" % [t for t in _TEXTS11 if kf.key_text(t)[0] != kf.kw_key(t)])


def _in11(key, text):
    return kf.key_in_text(key, kf.key_text(text))


_NO11 = [("ml", "HTML 상세페이지"), ("ml", "html"), ("ab", "TABLET 거치대"), ("ab", "ｔａｂｌｅｔ"), ("ab", "abc"), ("ab", "cab"), ("ml", "aiml"), ("xl", "XXL"),
         ("합성냄비패딩ab", "합성냄비패딩abc를 권합니다"), ("tv", "tvn 방송"), ("k2", "ak2"), ("ml", "mlops 방식"), ("ml", "xmlrpc")]
_YES11 = [("ml", "500ml 용량"), ("ml", "500 ml"), ("ml", "500㎖"), ("ml", "ML"), ("ml", "AI ML 모델"), ("ml", "(ml)"), ("ml", "ml형"), ("ml", "용량ml"), ("ml", "ht ml"),
          ("ab", "AB형"), ("ab", "ＡＢ"), ("ab", "A B"), ("ab", "tablet 과 AB"), ("xl", "2XL"), ("k2", "k20"), ("k2", "가k2"), ("tv", "LG TV 거치대"),
          ("합성냄비패딩ab", "합성 냄비 패딩 ＡＢ를 권합니다"), ("합성냄비패딩ab", "합 성 냄 비 패 딩 a b"), ("패딩", "패딩턴"), ("냄비", "스텐냄비abc"),
          ("ml", "ML model 방식"), ("ml", "use ML model"), ("ab", "tab ab let"), ("합성냄비패딩ab", "합성냄비패딩 AB set")]
ok(kf.key_text("ab  cd	e")[1] == [True, False, True, False, True] and kf.key_text(chr(0x3000) + "가 ＡＢ")[1] == [True, True, False] and kf.key_text("")[1] == [],
   "K2: 공백 표시는 「이 글자 바로 앞에 공백이 있었는가」다(글의 첫 글자는 늘 경계)")
ok(kf.key_in_text("ml", ("html", [])) and kf.key_in_text("ml", ("html", [True])) and not kf.key_in_text("ml", ("html", [True, False, False, False])),
   "K2: 공백 표시가 글자열과 어긋나면 경계를 모르는 것이다 — 종전처럼 글자 겹침으로 걸린다(빼는 쪽)")
ok(not any(_in11(k, t) for k, t in _NO11) and all(_in11(k, t) for k, t in _YES11) and not _in11("", "가나다") and not _in11("ab", ""),
   "K2: 열쇠의 가장자리가 영문자면 공백 없이 붙은 영문자 옆에서는 걸리지 않는다 — 숫자 · 한글 · 기호 · 공백 옆과 한글 열쇠는 종전 그대로: %s / %s"
   % ([(k, t) for k, t in _NO11 if _in11(k, t)], [(k, t) for k, t in _YES11 if not _in11(k, t)]))

print(f"keyword_fit: {passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
