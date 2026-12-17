"""회귀 — 맞춤제안서 v3: 로직분석 인계 자료 → 제안서 재료(facts)·문장(copy) (2026-10-26)

지키는 것:
  ① facts — 보고서 숫자를 그대로 옮긴다(검색량·경쟁강도·리뷰·평점 내림·상세 점수·SEO·순위 미노출·
     데이터랩 최고 달·평균·요일(0 제외)·진입 점수·공략 키워드(정보성·높음 제외)·월 표기).
  ② copy(규칙 문장) — 모든 칸이 차고 · 금지어·금액·태그 없음 · validate 를 스스로 통과한다(사실값에 없는 숫자 0).
  ③ validate — AI 문장 중 낯선 숫자·금액·금지어·모르는 칸·너무 긴 칸은 버린다.
  ④ generate — 키 없으면 규칙 문장 · 가짜 AI 응답 중 통과한 칸만 바꾼다 · AI 가 죽어도 규칙 문장.
  ⑤ enrich — v3 가 아니면 원본 그대로 · v3 면 facts/copy/copyMeta 를 붙이고 원본 dict 는 안 고친다 ·
     재료 정리가 실패해도 예외 없이 원본을 돌려준다.
  ⑥ 조사 j() — 받침에 맞게 은/는·이/가·을/를.
  ⑦ main.py 가 /api/sales-bundle 에서 v3 일 때만 enrich 를 부른다(소스 검사).
"""
import copy as _copy
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.abspath(os.path.join(HERE, "..")))
sys.path.insert(0, HERE)

import proposal_copy as pc  # noqa: E402
import proposal_facts as pf  # noqa: E402
import proposal_v3 as pv  # noqa: E402
from proposal_fixture import bundle  # noqa: E402

# 순위를 못 잰 제안서의 AI 문장 — 기본은 「규칙 문장만」이다(7차 · 2026-12-15). 이 파일의 거르기 시험(validate · rank_state_said ·
# generate)은 「거르기」(filter)로 켜 놓고 돌린다. 기본값은 L2(6차 · 7차) 줄에서 _copy_mode(None, …) 로 따로 본다.
os.environ[pc.RANK_UNKNOWN_COPY_ENV] = "filter"

passed = failed = 0


def ok(cond, name):
    global passed, failed
    if cond:
        passed += 1
    else:
        failed += 1
        print("FAIL:", name)


# ① facts
f = pf.build(bundle())
ok(f["main"]["keyword"] == "블렌드원두", "분석 키워드")
ok(f["main"]["total"] == 110, "검색량 합 110")
ok(f["main"]["comp"] == "높음", "경쟁강도 높음")
ok(f["review"]["count"] == 50, "리뷰 50")
ok(f["review"]["rating"] == 4.8, "평점은 보고서처럼 내림 4.8")
ok(f["detail"]["score"] == 81 and f["detail"]["grade"] == "우수", "상세 81 우수")
ok("동영상" in (f["detail"]["missing"] or []), "상세 빠진 것에 동영상")
ok(f["seo"]["score"] == 31, "SEO 31")
# 2026-12-14 — 이 시험 자료는 경쟁 상품을 못 받은 분석이다(1페이지에서 본 상품 0개). 종전에는 「미노출」로 냈다.
ok(f["rank"]["status"] == "미확인" and f["rank"].get("reason") == "no_market_data", "경쟁 상품 자료를 못 받았으면 순위는 미확인(미노출 아님)")
ok(f["market"] == {"available": False} and f["version"] >= 3, "시장 자료 없음 표시 · 판본 3")
ok(f["datalab"]["peakMonthNames"][:1] == ["2026년 4월"], "최고 달 이름")
ok(f["datalab"]["avgIndex"] == 29, "평균 지수 29")
ok(f["datalab"]["peakDay"] == "수", "가장 많은 요일 수")
ok(f["entry"]["score"] == 50, "진입 점수 50")
ok(f["bid"] == {"pc1": 2400, "mobile1": 1800, "pc5": 700, "minPc": 70, "minMobile": 70}, "입찰가 모양")
tg = [t["keyword"] for t in f["keywords"]["targets"]]
ok(tg[:2] == ["커피원두", "원두1KG"], "공략 키워드 앞 둘")
ok("커피원두추천" not in tg, "정보성 키워드는 공략에서 뺀다")
ok("아라비카커피" not in tg, "경쟁 높음은 공략에서 뺀다")
ok(f["flags"]["exposureGap"] is None and f["flags"]["rankKnown"] is False and f["flags"]["weakest"] is None,
   "순위를 모르면 노출 결손·가장 약한 단계를 단정하지 않는다")
ok(f["flags"]["hasCompetitors"] is False, "경쟁 상품 없음 표시")
ok(pf.month_name("26.4") == "2026년 4월" and pf.month_name("2026-11") == "2026년 11월", "월 표기")
ok(pf.month_name("이상한값") == "이상한값", "못 읽으면 그대로")
ok(pf.to_int("< 10") == 5, "'< 10' 은 5")
json.dumps(f, ensure_ascii=False)  # 직렬화 가능해야 보관된다

# 업종 — 신고 #301: 상품 페이지에 업종이 없어도 광고주 분석·키워드 분석이 받아 둔 업종을 쓴다
ok(f["product"]["category"] == "식품 > 음료 > 커피 > 원두/생두" and f["product"]["categoryLeaf"] == "원두/생두",
   "업종 — 상품 페이지 값 우선")
b = bundle()
b["htmlDetail"]["reviewData"].pop("category")
b["advertiser"]["product_info"] = {"product_name": "원두", "category1": "식품", "category2": "커피", "category3": "원두"}
b["analysis"] = {"targetProductInfo": {"category1": "생활", "category2": "주방"}}
p = pf.build(b)["product"]
ok(p["category"] == "식품 > 커피 > 원두" and p["categoryLeaf"] == "원두", "업종 — 상품 페이지 없으면 광고주 분석(1~3단계)")
b["advertiser"]["product_info"] = {"product_name": "원두", "category1": "", "category2": ""}
p = pf.build(b)["product"]
ok(p["category"] == "생활 > 주방" and p["categoryLeaf"] == "주방", "업종 — 둘 다 없으면 키워드 분석")
b["analysis"] = {}
p = pf.build(b)["product"]
ok(p["category"] is None and p["categoryLeaf"] is None, "업종 — 어디에도 없으면 지어내지 않는다(None)")
b["htmlDetail"]["reviewData"]["category"] = {"wholeCategoryName": "x"}
ok(pf.build(b)["product"]["category"] is None, "업종 — 글자가 아닌 값은 버린다")
b["analysis"] = {"targetProductInfo": {"category1": "식품", "category2": "커피"}}
for bad in (123, True, {"a": 1}, [1]):
    b["advertiser"]["product_info"] = {"product_name": "원두", "category1": bad, "category2": bad}
    p = pf.build(b)["product"]
    ok(p["category"] == "식품 > 커피" and p["categoryLeaf"] == "커피",
       "업종 — 단계 칸의 글자 아닌 값(%r)은 버리고 다음 출처로" % (bad,))

# 빈 자료에도 예외 없이 돈다
empty = pf.build({"v3": True, "keyword": "x"})
ok(empty["rank"]["status"] in ("미확인", "미노출"), "빈 자료 순위")
ok(isinstance(pc.template(empty), dict), "빈 자료 규칙 문장")

# ② 규칙 문장
c = pc.template(f)
ok(set(c) == set(pc.FIELDS), "모든 칸이 찬다")
ok(all(isinstance(v, str) and v.strip() for v in c.values()), "빈 칸 없음")
good, bad = pc.validate(c, f)
ok({why for _, why in bad} <= {"순위 미확인 칸"}, "규칙 문장은 스스로 검사를 통과한다(순위 미확인을 다루는 칸은 잠긴 칸으로만 적힌다): %s" % bad)
ok(not any(w in v for v in c.values() for w in ("보장", "반드시", "확실히", "100%", "무조건")), "금지어 없음")
ok("29" in c["timing.b"] and "2026년 4월" in c["timing.b"], "시기 문장")
ok("원두/생두 상품을" in c["diag.situation"], "조사 을")
ok(f["keywords"]["targetsMissingInName"] == ["커피원두"], "상품명에 빠진 공략 키워드")
ok("'커피원두'" in c["summary.problem"] and "원두1KG" not in c["summary.problem"], "이미 상품명에 있는 키워드는 「없다」고 안 쓴다")
ok("원두1KG" not in c["data.gap1"], "부족한 부분도 빠진 것만")
gc = pc.template(pf.build(bundle()))
ok(gc == c, "같은 입력이면 같은 문장")

# ③ validate
v_ok, v_bad = pc.validate({
    "data.improve1": "평점 4.8점과 리뷰 50건을 갖췄습니다.",
    "summary.problem": "월 매출 300만원이 기대됩니다.",
    "summary.solution": "반드시 1위를 만듭니다.",
    "diag.situation": "판매량이 1234건입니다.",
    "없는칸": "x",
    "summary.conclusion": "가" * 999,
}, f)
reasons = dict(v_bad)
ok("data.improve1" in v_ok, "사실 숫자만 쓴 칸은 통과")
ok(reasons.get("summary.problem") == "금액", "금액은 버림")
ok(reasons.get("summary.solution") == "금지어", "금지어는 버림")
ok(str(reasons.get("diag.situation", "")).startswith("낯선 숫자"), "낯선 숫자는 버림")
ok(reasons.get("없는칸") == "모르는 칸", "모르는 칸은 버림")
ok(reasons.get("summary.conclusion") == "너무 김", "너무 긴 칸은 버림")


# ④ generate
r = pc.generate(f, api_key=None)
ok(r["copy"] == c and r["source"]["ai"] == [], "키 없으면 규칙 문장")


class _Blk:
    def __init__(self, t):
        self.text = t


class _Msg:
    def __init__(self, t):
        self.content = [_Blk(t)]


class FakeClient:
    def __init__(self, text=None, boom=False):
        self.text, self.boom, self.calls = text, boom, 0
        self.messages = self

    def create(self, **kw):
        self.calls += 1
        if self.boom:
            raise RuntimeError("down")
        return _Msg(self.text)


fake = FakeClient("```json\n" + json.dumps({
    "data.improve1": "리뷰 50건, 평점 4.8점의 신뢰를 이미 갖추셨습니다.",
    "summary.problem": "광고비 500만원이면 됩니다.",
}, ensure_ascii=False) + "\n```")
r = pc.generate(f, client=fake)
ok(fake.calls == 1, "AI 1회 호출")
ok(r["copy"]["data.improve1"].startswith("리뷰 50건, 평점"), "통과한 칸만 AI 문장")
ok(r["copy"]["summary.problem"] == c["summary.problem"], "버린 칸은 규칙 문장")
ok(r["source"]["ai"] == ["data.improve1"], "출처 기록")
r = pc.generate(f, client=FakeClient(boom=True))
ok(r["copy"] == c and any("AI 호출 실패" in p for p in r["aiProblems"]), "AI 가 죽어도 규칙 문장")
r = pc.generate(f, client=FakeClient("설명만 있고 JSON 없음"))
ok(r["copy"] == c, "JSON 아니면 규칙 문장")

# ⑤ enrich
raw = {"keyword": "a"}
ok(pv.enrich(raw) is raw, "v3 아니면 그대로")
src = bundle()
before = _copy.deepcopy(src)
out = pv.enrich(src, api_key="")
ok(src == before, "원본 dict 는 안 고친다")
ok(out["facts"]["main"]["keyword"] == "블렌드원두" and set(out["copy"]) == set(pc.FIELDS), "facts·copy 붙음")
ok(out["copyMeta"]["source"]["ai"] == [], "키 없으면 AI 칸 0")
ok(out["htmlDetail"] == src["htmlDetail"], "원본 자료는 함께 남는다")
broken = {"v3": True, "related": "깨진값", "datalab": 3, "htmlDetail": [1], "advertiser": "x", "volume": "y"}
try:
    out2 = pv.enrich(broken, api_key="")
    ok(isinstance(out2, dict), "깨진 자료에도 dict")
except Exception as e:  # noqa: BLE001
    ok(False, "깨진 자료에서 예외: %r" % e)
json.dumps(out, ensure_ascii=False)
ok("inputs" not in out, "입력값을 안 보내면 inputs 없음")
src_in = bundle()
src_in["inputs"] = {"salesMan": "3000", "adMan": 300.4, "evil": "<script>"}
out_in = pv.enrich(src_in, api_key="")
ok(out_in["inputs"] == {"salesMan": 3000, "adMan": 300}, "월 매출·월 광고비(만원)는 숫자만 남긴다")
for bad in ({"salesMan": -1}, {"salesMan": "abc"}, {"salesMan": True}, {"adMan": 10 ** 9}, "문자열", None):
    t = bundle(); t["inputs"] = bad
    ok("inputs" not in pv.enrich(t, api_key=""), "이상한 입력값은 버린다: %r" % (bad,))
broken_in = {"v3": True, "related": "깨진값", "datalab": 3, "inputs": {"salesMan": 100}}
ok(pv.enrich(broken_in, api_key="").get("inputs") == {"salesMan": 100}, "재료 정리 실패해도 입력값은 남는다")

# ⑥ 조사
ok(pc.j("상점", "은") == "상점은" and pc.j("스토어", "은") == "스토어는", "은/는")
ok(pc.j("원두", "을") == "원두를" and pc.j("생두상품", "을") == "생두상품을", "을/를")
ok(pc.j("'원두1KG'", "이") == "'원두1KG'이", "끝이 한글 아니면 받침 쪽")

# ⑦ main.py 배선
src_main = open(os.path.join(HERE, "..", "main.py"), encoding="utf-8").read()
i = src_main.find('@app.post("/api/sales-bundle")')
seg = src_main[i:i + 1600]
ok('payload.get("v3")' in seg and "proposal_v3.enrich(payload, fetch=_proposal_fetchers())" in seg, "v3 일 때 enrich(추가 자료 받기 포함)")
ok("get_proposal_search_months" in src_main and "get_proposal_search_days" in src_main, "통합검색 월별·일별 배선")
ok('"searched_depth": len(all_products)' in src_main, "순위를 찾아본 깊이를 광고주 분석이 준다")
ok("sales_bundle.put(conn, payload" in seg, "enrich 결과를 보관")

# ⑧ 2026-12-14 영업팀 요청 — 「못 받은 것」과 「없는 것」을 가른다 · 통합검색 추이 · 관심고객수
import detail_extras as de   # noqa: E402


def with_market(rank=None):
    """경쟁 상품을 받은 분석(1페이지 80개 · 500위까지 찾아봄)."""
    bb = bundle()
    bb["advertiser"]["market_data_available"] = True
    bb["advertiser"]["ranking"] = {"current_rank": rank, "page_number": None, "total_searched": 80, "searched_depth": 500}
    bb["advertiser"]["competitor_comparison"] = {"items": [{"price": 30000, "store_name": "가게A"}, {"price": 40000, "store_name": "가게B"}],
                                                 "stats": {"avg_price": 35000}}
    return bb


fm = pf.build(with_market())
ok(fm["rank"] == {"status": "미노출", "rank": None, "page": None, "searched": 500}, "경쟁 상품을 받고도 못 찾았으면 미노출 · 찾아본 깊이 500")
ok(fm["flags"]["exposureGap"] is True and fm["flags"]["weakest"] == "유입" and fm["flags"]["marketData"] is True, "미노출이면 노출 결손 · 가장 약한 단계 유입")
cm = pc.template(fm)
ok("노출 결손" in cm["summary.conclusion"] and "「유입」" in cm["funnel.killer"], "순위를 쟀을 때의 문장은 종전 그대로")
ok(pc.validate(cm, fm)[1] == [], "미노출 규칙 문장도 검사를 통과한다")
fr = pf.build(with_market(rank=12))
ok(fr["rank"]["status"] == "노출" and fr["rank"]["rank"] == 12 and fr["rank"]["page"] == 1 and fr["flags"]["exposureGap"] is False, "찾았으면 노출")
old = bundle()
old["advertiser"].pop("market_data_available", None)
old["advertiser"]["ranking"] = {"current_rank": None, "total_searched": 80}
ok(pf.build(old)["rank"]["status"] == "미노출", "옛 자료(표시 없음) — 1페이지를 봤으면 미노출")
old["advertiser"]["ranking"] = {"current_rank": None, "total_searched": 0}
ok(pf.build(old)["rank"]["status"] == "미확인", "옛 자료(표시 없음) — 본 상품이 0개면 미확인")
old["advertiser"]["ranking"] = {"current_rank": None, "searched_depth": 500}
r_depth = pf.build(old)
ok(r_depth["rank"] == {"status": "미노출", "rank": None, "page": None, "searched": 500} and r_depth["flags"]["exposureGap"] is True,
   "옛 자료(표시 없음) — 찾아본 깊이만 있어도 찾아본 것이다(미노출 · 깊이 유지): %s" % r_depth["rank"])
ok(pf.build({"v3": True, "keyword": "x"})["rank"].get("reason") == "not_measured", "광고주 분석을 안 돌렸으면 미확인(안 잼)")

# 순위를 모를 때의 규칙 문장 — 노출이 없다고 단정하지 않는다
RANK_WORDS = ("미노출", "노출 결손", "결손", "노출되지 않", "보이지 않아", "가장 큰 누수")
ok(not any(w in v for v in c.values() for w in RANK_WORDS), "순위 미확인 — 규칙 문장에 노출 단정이 없다")
ok("확인하지 못" in c["summary.now"] and "확인하지 못" in c["diag.bottleneck"] and "확인하지 못" in c["funnel.killer"], "순위 미확인을 그대로 말한다")
no_rv = bundle()
no_rv["htmlDetail"]["scores"] = {"total": 40}
c2 = pc.template(pf.build(no_rv))
ok("「구매」" in c2["funnel.killer"] and "유입 단계는 순위를 확인한 뒤" in c2["funnel.killer"], "순위는 모르지만 확인된 약점(상세)은 말한다")
# ── 순위 미확인일 때의 AI 문장(2026-12-14 독립 확인 2회 뒤) ──
#  ① 규칙 문장이 순위·노출·유입을 말하는 칸은 AI 문장을 쓰지 않는다 · ② 나머지 칸은 그 주제를 꺼내면(상태든 계획이든) 버린다
LOCKED = pc.rank_locked(c)
ok({"summary.now", "diag.bottleneck", "funnel.killer", "summary.conclusion", "summary.solution", "timing.killer", "targets.killer"} <= LOCKED
   and "summary.problem" not in LOCKED and "voc.killer" not in LOCKED and len(LOCKED) < len(c) / 2,
   "순위·노출·유입을 말하는 규칙 문장 칸을 가린다(「확인하지 못했다」 칸 + 「노출을 늘린다」 칸): %s" % sorted(LOCKED))
ok(all(not pc.rank_state_said(pc.keyword_fit.nospace(v), quote=k.startswith("voc.hook")) for k, v in c.items() if isinstance(v, str) and k not in LOCKED),
   "잠기지 않은 칸의 규칙 문장에는 순위·노출·유입 얘기가 없다")
v_ok2, v_bad2 = pc.validate({"summary.now": "리뷰 50건의 신뢰를 갖춘 상점입니다.",
                             "diag.bottleneck": "상세페이지는 잘 갖춰져 있습니다.",
                             "summary.problem": "순위는 이번 분석에서 확인하지 못했습니다.",
                             "summary.solution": "12개 품목을 노출·전환·재구매 3축으로 통합 운영해 매출을 끌어올립니다.",
                             "voc.killer": "리뷰가 말하는 장점을 광고 문구로 옮깁니다."}, f)
ok(dict(v_bad2).get("summary.now") == "순위 미확인 칸" and dict(v_bad2).get("diag.bottleneck") == "순위 미확인 칸",
   "순위 미확인 — 그 사실을 다루는 칸은 AI 가 무엇을 쓰든 규칙 문장을 쓴다: %s" % v_bad2)
ok(dict(v_bad2).get("summary.problem") == "순위 언급" and dict(v_bad2).get("summary.solution") == "순위 미확인 칸" and "voc.killer" in v_ok2,
   "순위 미확인 — 다른 칸은 순위를 말하면(정직한 말이어도) 버리고, 그 주제를 꺼내지 않은 문장은 살린다: %s" % v_bad2)
ok(pc.validate({"summary.now": "현재 쇼핑 검색에서 미노출 상태입니다.", "diag.bottleneck": "상세페이지는 잘 갖춰져 있습니다."}, fm)[1] == [],
   "순위를 쟀으면 잠그지 않고 미노출이라고 써도 된다")
# 독립 확인이 낸 문장들 — 없다 · 있다 · 정직한 말 모두 버린다(규칙 문장이 대신한다)
SAID = ["이 상품은 검색 결과에 나옵니다.", "이 상품은 현재 검색 결과에 표시되지 않습니다.", "노출이 확인되지 않았으므로 미노출을 뜻하지 않습니다.",
        "순위 미확인은 미노출을 뜻하지 않습니다.", "이 상품은 검색 결과에 나오지 않습니다.", "노출은 확보했습니다.", "이미 1페이지에 올라와 있습니다.",
        "현재 쇼핑 검색에서 미노출 상태입니다.", "상위 노출이 확인되지 않아 노출이 부족합니다.", "노출을 확보했습니다.", "상위 노출 확보에 성공했습니다.",
        "노출 확보 상태입니다.", "검색하면 바로 보입니다.", "구매자 눈에 잘 띕니다.", "상품이 묻혀 있습니다.", "유입부터 막혀 있습니다.", "유입이 거의 없습니다.",
        "검색에서 잘 보이지 않습니다.", "쇼핑탭에서 상위에 자리 잡고 있습니다.", "순위가 낮습니다.", "노출을 늘리는 데 성공했습니다.", "이미 상위권에 진입했습니다.",
        "상위 노출을 확보하고 있습니다.", "검색 결과 첫 화면에 보입니다.", "노출 양호.", "순위권 밖입니다.", "노출을 확보한 상태입니다.",
        "상위 노출을 확보하는 것이 먼저이며, 순위는 상담 때 함께 확인해 우선순위를 정합니다."]
leaked = [t for t in SAID if "summary.problem" in pc.validate({"summary.problem": t}, f)[0]]
ok(leaked == [], "순위 미확인 — 노출·순위 상태를 말하는 문장은 통과하지 않는다: %s" % leaked)
# 앞으로 할 일을 말해도 그 주제를 꺼내면 버린다(독립 확인 4차 — 「계획 꼴」 예외를 없앴다). 그 주제를 꺼내지 않은 문장만 남는다.
PLAN = ["상위 노출을 확보하는 것이 먼저입니다.", "상품명 정비와 쇼핑검색광고를 함께 진행하면 빠르게 노출을 늘릴 수 있습니다.",
        "수요가 오르는 때에는 그 자산으로 최저 비용에 1페이지를 선점합니다.", "이 키워드로 먼저 노출·리뷰를 쌓은 뒤 다음 장의 연관 키워드로 넓혀 갑니다.",
        "검색 수요는 있으면서 경쟁이 덜한 키워드부터 1페이지를 점령하는 방식입니다."]
kept_plan = [t for t in PLAN if "summary.problem" in pc.validate({"summary.problem": t}, f)[0]]
ok(kept_plan == [], "순위 미확인 — 앞으로 할 일이어도 순위·노출·유입을 꺼낸 문장은 쓰지 않는다(규칙 문장이 맡는다): %s" % kept_plan)
CLEAN = ["쌓이는 데이터로 구간별 우선순위를 다시 정합니다.", "검색량이 큰 키워드부터 공략합니다.", "리뷰 50건의 신뢰를 갖췄습니다."]
dropped = [t for t in CLEAN if "summary.problem" not in pc.validate({"summary.problem": t}, f)[0]]
ok(dropped == [], "순위 미확인 — 그 주제를 꺼내지 않은 문장은 살린다(우선순위 · 검색량): %s" % dropped)
ok(all("summary.problem" in pc.validate({"summary.problem": t}, fm)[0] for t in SAID if "12" not in t),
   "순위를 쟀으면 그 문장들은 종전처럼 통과한다")
ok("voc.hook1.use" in pc.validate({"voc.hook1.use": "원하는 맛을 찾지 못했다는 후기를 광고 문구에 씁니다."}, f)[0]
   and dict(pc.validate({"summary.problem": "고객이 상품을 찾지 못하고 있습니다."}, f)[1]).get("summary.problem") == "순위 언급",
   "「찾지 못」 — 리뷰 인용 칸은 살리고 다른 칸은 버린다")
# 규칙 문장을 그대로 돌려줘도 결과는 규칙 문장이다 — 잠긴 칸 · 상태를 말하는 칸만 '버림'으로 적히고 그 밖의 이유는 없다
self_bad = pc.validate(c, f)[1]
ok({k for k, _ in self_bad} == LOCKED and {why for _, why in self_bad} == {"순위 미확인 칸"},
   "순위 미확인 규칙 문장 — 잠긴 칸 말고는 스스로의 검사에 걸리지 않는다: %s" % self_bad)


class _FakeMsg:
    def __init__(self, text):
        self.content = [type("B", (), {"text": text})()]


class _FakeClient:
    def __init__(self, text):
        self.messages = self
        self._t = text

    def create(self, **kw):
        return _FakeMsg(self._t)


import json as _json
_ai = {"summary.now": "이 상품은 검색 결과에 나옵니다.", "diag.bottleneck": "노출은 이미 확보했습니다.",
       "summary.problem": "이 상품은 현재 검색 결과에 표시되지 않습니다.", "summary.solution": "노출·전환·재구매를 함께 끌어올립니다.",
       "voc.killer": "리뷰가 말하는 장점을 광고 문구로 옮깁니다."}
_gen = pc.generate(f, client=_FakeClient(_json.dumps(_ai, ensure_ascii=False)))
ok(_gen["copy"]["summary.now"] == c["summary.now"] and _gen["copy"]["diag.bottleneck"] == c["diag.bottleneck"]
   and _gen["copy"]["summary.problem"] == c["summary.problem"] and _gen["copy"]["summary.solution"] == c["summary.solution"]
   and _gen["copy"]["voc.killer"] == _ai["voc.killer"] and _gen["source"]["ai"] == ["voc.killer"],
   "generate — 순위 미확인이면 순위를 말한 AI 문장 자리에 규칙 문장이 들어간다: %s" % _gen["source"]["ai"])
ok("facts.rank.status" in pc.prompt(f, c) and "facts.product.name" in pc.prompt(f, c), "프롬프트에 순위·상품명 미확인 규칙")
# ── 독립 확인 3차 L2 — 「버릴 꼴」 목록 밖의 직접 단정도 통과하지 않는다(주제어가 든 문장은 「앞으로 할 일」 꼴만 남긴다) ──
SAID3 = ["현재 검색 순위 1등입니다.", "현재 검색 유입량은 전혀 없습니다.", "검색 랭킹 최상위입니다.", "네이버 쇼핑 랭킹 선두입니다.",
         "방문자가 거의 없는 상점입니다.", "트래픽이 발생하지 않고 있습니다.", "유입량이 적습니다.", "검색 유입이 적은 편입니다.",
         "1등을 목표로 공략합니다.", "낮은 순위를 끌어올리겠습니다.", "부족한 노출을 늘리겠습니다.", "떨어진 순위를 회복하겠습니다.",
         "현재 노출을 유지하면서 전환을 높입니다.", "노출을 유지합니다.", "상위 랭크에 올라 있는 상품입니다.", "첫 페이지 밖에 있는 상품을 올리겠습니다.",
         "검색 결과 2페이지에 머물러 있습니다.", "아직 노출을 확보하지 못한 만큼 광고를 집행합니다.", "이미 확보한 노출을 더 늘리겠습니다.",
         "유입 감소가 뚜렷합니다.", "검색해도 나오지 않는 상품입니다.", "검색 순위 상위권입니다.", "네이버 쇼핑 최상위입니다.", "검색 점유율이 낮습니다.",
         "클릭률이 낮습니다.", "고객에게 도달하지 못합니다.", "이 상품은 1페이지 상품입니다.", "TOP 10 안에 있습니다.", "노출 순위 개선이 시급합니다.",
         "고객이 상품을 발견하기 어렵습니다.", "조회수가 낮은 상품입니다.", "쇼핑 검색 최상단에 자리합니다.", "키워드 검색 시 맨 위에 나옵니다."]
leaked3 = [t for t in SAID3 if not pc.rank_state_said(pc.keyword_fit.nospace(t))]
ok(leaked3 == [], "L2(3차): 순위·노출·유입을 지금 상태로 말한 문장은 목록에 없던 꼴이어도 통과하지 않는다: %s" % leaked3)
CLEAN3 = ["1등급 한우만 쓰는 점을 앞세웁니다.", "썸네일과 상세페이지 첫 화면에 리뷰 문장을 씁니다.", "검색 수요가 오르는 12월 전에 준비합니다.",
          "우선순위가 높은 키워드부터 진행합니다.", "검색 시즌에 맞춰 상세페이지를 고칩니다.", "상위 키워드부터 차례로 공략합니다.",
          "고객의 검색어에 맞춰 상품명을 정비합니다.", "검색 키워드와 상세페이지 문구를 맞춥니다.", "쇼핑검색광고와 상품명 정비를 함께 진행합니다.",
          "상세페이지 상단에 리뷰를 배치합니다.", "'커피원두'는 검색량이 큰 키워드입니다.", "desktop 거치대와 함께 쓰는 장면을 보여 줍니다."]
dropped3 = [t for t in CLEAN3 if pc.rank_state_said(pc.keyword_fit.nospace(t))]
ok(dropped3 == [], "L2(3차): 순위와 무관한 말(1등급 · 우선순위 · 상세페이지 첫 화면 · 검색량 · 검색어 · 상위 키워드)은 살린다: %s" % dropped3)
# ── 독립 확인 4차 L2 — 「앞으로 할 일」 예외를 없앴다. 지금 상태를 전제하고 계획을 덧붙인 문장이 통과했기 때문이다 ──
SAID4 = ["방문자가 많아 구매 전환 개선에 집중합니다.", "검색 노출 빈도가 높아 구매 전환에 집중합니다.", "클릭이 많아 전환만 잡으면 됩니다.",
         "방문은 충분하니 전환에 집중합니다.", "유입이 이렇게 많으면 전환만 잡으면 됩니다.", "검색 상위 상품답게 리뷰를 강화합니다.",
         "노출 덕분에 늘어난 판매를 리뷰로 잇겠습니다.", "노출을 확보한 만큼 전환에 집중합니다.", "노출을 늘려 온 흐름을 이어 갑니다.",
         "노출을 늘리는 데 집중합니다.", "쇼핑검색광고로 유입을 늘립니다.", "10위권 진입을 목표로 운영합니다.", "도달을 넓히는 광고를 집행합니다.",
         "공략 키워드의 1페이지 진입을 목표로 상품명을 정비합니다.", "순위를 측정하겠습니다.", "노출 여부를 확인하겠습니다.", "유입 경로를 점검하겠습니다.",
         "신규 유입이 적으면 재구매만으로는 매출이 오르기 어렵습니다.", "우리 상품은 잘 검색됩니다.", "검색되지 않는 상품입니다.",
         "검색 1순위 상품입니다.", "1페이지 경쟁 상품의 하나입니다.", "쇼핑 클릭이 많아 구매 전환에 집중합니다.", "네이버 쇼핑 베스트 상품입니다.",
         "'블렌드원두'로 검색되는 상품입니다.", "검색하는 고객에게 잘 보입니다.", "조회가 많아 전환에 집중합니다.", "시장 점유가 높은 상품입니다.",
         "카테고리 넘버원 상품입니다.", "카테고리 1순위 상품입니다."]
leaked4 = [t for t in SAID4 if "summary.problem" in pc.validate({"summary.problem": t}, f)[0]]
ok(leaked4 == [], "L2(4차): 순위 미확인 — 순위·노출·유입을 꺼낸 문장은 상태든 계획이든, 상태를 전제한 계획이든 쓰지 않는다: %s" % leaked4)
_ai4 = {"summary.now": "방문자가 많아 구매 전환 개선에 집중합니다.", "summary.problem": "방문자가 많아 구매 전환 개선에 집중합니다.",
        "market.killer": "검색 노출 빈도가 높아 구매 전환에 집중합니다.", "voc.killer": "리뷰가 말하는 장점을 광고 문구로 옮깁니다."}
_gen4 = pc.generate(f, client=_FakeClient(_json.dumps(_ai4, ensure_ascii=False)))
ok(all(_gen4["copy"][k] == c[k] for k in ("summary.now", "summary.problem", "market.killer")) and _gen4["source"]["ai"] == ["voc.killer"]
   and not any("방문자" in v or "노출 빈도" in v for v in _gen4["copy"].values() if isinstance(v, str)),
   "L2(4차): generate — 「방문자가 많아 …에 집중합니다」는 잠긴 칸에도 열린 칸에도 실리지 않는다: %s" % _gen4["source"]["ai"])
ok(all("summary.problem" in pc.validate({"summary.problem": t}, fm)[0] and "summary.problem" in pc.validate({"summary.problem": t}, fr)[0]
       for t in SAID4 if not any(ch.isdigit() for ch in t)),
   "L2(4차): 순위를 쟀으면(노출 · 미노출) 그 문장들은 종전처럼 통과한다")
ok("아예 말하지 마라" in pc.prompt(f, c), "L2(4차): AI 지시문도 그 주제를 아예 쓰지 말라고 한다")
# ── 독립 확인 5차 L2 — 「월 ○회 검색되는」을 빼 주던 틈으로 「매회 검색할 때마다 … 맨 먼저 나옵니다」가 지나갔다 ──
#   · 「검색」 앞의 「회」 예외를 없앴다(「월 ○회 검색되는」도 주제어다 — 그 말을 쓰는 규칙 문장 칸은 잠긴다).
#   · 자리를 말하는 낱말(맨 먼저 · 맨 앞 · 가장 위 · 첫 번째)을 주제어로 넣었다.
#   · 「어디서(검색 · 네이버 · 쇼핑) + 나온다/보인다/뜬다」가 한 문장에 있으면 버린다 — 예외로 둔 '검색어'·'검색량'이 든 문장도.
SAID5 = ["매회 검색할 때마다 이 상품이 맨 먼저 나옵니다.", "매번 검색할 때 이 상품이 바로 나옵니다.", "월 3,000회 검색되는 키워드에서 늘 보입니다.",
         "검색어를 넣으면 이 상품이 바로 나옵니다.", "검색량이 많은 키워드에서 이 상품이 잘 보입니다.", "검색 키워드를 치면 이 상품이 뜹니다.",
         "네이버에서 이 상품이 맨 먼저 나옵니다.", "쇼핑에서 바로 나옵니다.", "네이버 쇼핑에서 쉽게 찾을 수 있습니다.", "가격비교에 이미 올라와 있습니다.",
         "고객이 찾는 말 가장 위에 이 상품이 있습니다.", "목록 맨 앞에 자리한 상품입니다.", "첫 번째로 보이는 상품입니다.", "경쟁 상품보다 먼저 나옵니다.",
         "'커피원두'는 월 26,340회 검색되는 키워드입니다."]
leaked5 = [t for t in SAID5 if not pc.rank_state_said(pc.keyword_fit.nospace(t))]
ok(leaked5 == [], "L2(5차): 검색 결과에 어떻게 나오는지를 말한 문장은 「회 검색」·예외 낱말·자리 말로 돌려 써도 통과하지 않는다: %s" % leaked5)
CLEAN5 = ["검색량이 많은 달에 맞춰 리뷰를 쌓습니다.", "검색어와 상품명을 맞춥니다.", "검색광고 예산을 수요일에 모읍니다.", "배송 일정을 제품 설명에 적으세요.",
          "리뷰가 말하는 장점을 광고 문구로 옮깁니다.", "네이버페이 혜택을 상세페이지에 적습니다.", "쇼핑 고객이 묻는 말을 상세페이지 앞쪽 문단에 답합니다."]
dropped5 = [t for t in CLEAN5 if pc.rank_state_said(pc.keyword_fit.nospace(t))]
ok(dropped5 == [], "L2(5차): 검색 수요 · 검색어 · 광고 · 상세페이지 얘기는 살린다: %s" % dropped5)
_ai5 = {"summary.now": "매회 검색할 때마다 이 상품이 맨 먼저 나옵니다.", "summary.problem": "매회 검색할 때마다 이 상품이 맨 먼저 나옵니다.",
        "market.killer": "검색어를 넣으면 이 상품이 바로 나옵니다.", "voc.killer": "리뷰가 말하는 장점을 광고 문구로 옮깁니다."}
_gen5 = pc.generate(f, client=_FakeClient(_json.dumps(_ai5, ensure_ascii=False)))
ok(all(_gen5["copy"][k] == c[k] for k in ("summary.now", "summary.problem", "market.killer")) and _gen5["source"]["ai"] == ["voc.killer"]
   and not any("맨 먼저" in v or "바로 나옵니다" in v for v in _gen5["copy"].values() if isinstance(v, str)),
   "L2(5차): generate — 「매회 검색할 때마다 … 맨 먼저 나옵니다」는 잠긴 칸에도 열린 칸에도 실리지 않는다: %s" % _gen5["source"]["ai"])
ok(all("summary.problem" in pc.validate({"summary.problem": t}, fm)[0] and "summary.problem" in pc.validate({"summary.problem": t}, fr)[0]
       for t in SAID5 if not any(ch.isdigit() for ch in t)),
   "L2(5차): 순위를 쟀으면(노출 · 미노출) 그 문장들은 이 검사를 타지 않는다(숫자가 든 문장은 숫자 검사가 따로 본다)")
ok(len(pc.rank_locked(c)) == 17 and not [k for k, v in c.items() if isinstance(v, str) and k not in pc.rank_locked(c) and pc.rank_state_said(pc.keyword_fit.nospace(v))],
   "L2(5차): 시험 자료에서 잠기는 칸은 17개 그대로 · 열린 칸의 규칙 문장은 스스로 검사를 통과한다: %s" % len(pc.rank_locked(c)))
# ── L2(6차) — 독립 확인 5차: 「매회 검색할 때마다 …」가 '회검색' 예외로 샜다. 예외를 없애고, 「어디서 + 경쟁 속 처지」 짝을 더했다.
SAID6 = ["'곰탕' 검색어에서 이 상품이 우세합니다.", "검색량이 큰 키워드인데 이 상품은 경쟁 상품에 밀려 있습니다.", "네이버에서 이 상품은 경쟁사보다 앞서 있습니다.",
         "쇼핑에서 이 상품의 존재감이 약합니다.", "검색어를 넣어도 이 상품을 만나기 어렵습니다.", "검색어 기준으로 이 상품은 뒤쪽에 있습니다.",
         "네이버 쇼핑 2쪽에 머물러 있습니다.", "검색어에서 이 상품이 눈에 들어오지 않습니다.", "검색어 '곰탕'으로는 이 상품이 선택받기 어렵습니다.",
         "네이버 쇼핑에서 이 상품은 경쟁에서 뒤처져 있습니다.", "쇼핑 화면 아래쪽에 있어 고객이 지나칩니다.", "검색어를 치면 경쟁 상품만 줄줄이 이어집니다.",
         "매회 검색할 때마다 이 상품이 맨 먼저 나옵니다.", "회검색 때마다 잘 보입니다.", "재검색해도 이 상품이 나옵니다.", "검색량이 많은 키워드에서 자리를 잡지 못했습니다.",
         "매회 검색 상단을 지킵니다.",                                                 # '회검색' 예외가 있던 자리 — 주제어(검색)로만 잡힌다
         "키워드를 입력하면 이 상품이 먼저 보입니다.", "이 상품이 맨 앞에 있습니다.",   # 자리 낱말로만 잡힌다
         "검색어를 넣으면 이 상품이 바로 나옵니다."]                                    # 「어디서 + 나온다」 짝으로만 잡힌다
leaked6 = [t for t in SAID6 if not pc.rank_state_said(pc.keyword_fit.nospace(t))]
ok(leaked6 == [], "L2(6차): 「어디서(검색·네이버·쇼핑) + 나온다/보인다/밀린다」는 예외 낱말(검색어·검색량)이 있어도 버린다: %s" % leaked6)
CLEAN6 = ["가격은 네이버 쇼핑 평균보다 낮습니다.", "'커피원두'는 검색량이 큰 키워드입니다.", "검색 수요가 겨울에 커집니다.", "리뷰 수가 경쟁 상품보다 적습니다.",
          "쇼핑 고객이 묻는 말을 상세페이지 앞쪽 문단에 답합니다.", "검색어와 상품명을 맞춥니다."]
dropped6 = [t for t in CLEAN6 if pc.rank_state_said(pc.keyword_fit.nospace(t))]
ok(dropped6 == [], "L2(6차): 가격 · 검색 수요 · 리뷰 · 상세페이지 얘기는 살린다: %s" % dropped6)
# 선언한 한계 — 주제어도 「어디서」 낱말도 없는 돌려 말하기는 낱말 목록으로 거르지 못한다(조건 글에 적은 그대로).
# 그 길까지 닫는 방법은 하나다 — 순위를 못 잰 제안서에 AI 문장을 쓰지 않는 것. 7차부터 그것이 기본이다(아래 스위치 시험).
LIMIT6 = ["고객이 '곰탕'을 찾으면 이 상품이 바로 나옵니다.", "이 상품은 경쟁 상품보다 뒤에 있습니다.", "스크롤을 한참 내려야 이 상품을 만날 수 있습니다.",
          "이 키워드에서 이 상품은 열세입니다."]
ok(not any(pc.rank_state_said(pc.keyword_fit.nospace(t)) for t in LIMIT6)
   and all("voc.killer" in pc.validate({"voc.killer": t}, f)[0] for t in LIMIT6),
   "L2(6차 · 선언한 한계): 목록 밖의 돌려 말하기는 「거르기」 설정에서 걸러지지 않는다 — 이 줄이 깨지면 조건 글의 한계 문장도 함께 고친다")
# ── L2(7차) — 독립 확인 6차: 「네이버 쇼핑(example.test)에서 이 상품이 잘 보입니다.」가 주소의 점에서 문장이 갈려 지나갔다.
#    글은 공백을 뗀 뒤라 마침표가 문장 끝인지 알 수 없다 → 「어디서 + 나온다/밀린다」 짝은 문장을 나누지 않고 **칸 전체**에서 본다.
SAID7 = ["네이버 쇼핑(example.test)에서 이 상품이 잘 보입니다.", "네이버 쇼핑 ver.2 화면에서 이 상품이 잘 보입니다.", "쇼핑 탭(m.shop)에서는 경쟁 상품에 밀려 있습니다.",
         "네이버 쇼핑! 여기서 이 상품이 잘 보입니다.", "쇼핑 고객이 많습니다. 이 상품이 잘 보입니다.", "네이버 쇼핑 평점 4.8 상품인데 뒤쪽에 있습니다.",
         "검색어 'a.b'를 넣으면 이 상품이 바로 나옵니다.", "포털(naver.com)에서 이 상품을 찾기 어렵습니다."]
leaked7 = [t for t in SAID7 if not pc.rank_state_said(pc.keyword_fit.nospace(t))]
ok(leaked7 == [] and all(dict(pc.validate({"voc.killer": t}, f)[1]).get("voc.killer") == "순위 언급" for t in SAID7[:1]),
   "L2(7차): 「어디서 + 나온다/밀린다」는 사이에 주소·소수점·느낌표·마침표가 있어도 버린다(문장을 나누지 않는다): %s" % leaked7)
ok(not [t for t in CLEAN6 + CLEAN5 if pc.rank_state_said(pc.keyword_fit.nospace(t))],
   "L2(7차): 칸 전체에서 봐도 가격 · 검색 수요 · 리뷰 · 상세페이지 얘기는 살린다")
# 대가 — 한 칸에 「쇼핑」과 「돋보입니다」가 다른 문장으로 들어 있어도 그 칸은 규칙 문장으로 돌아간다(문장을 나누지 않으므로).
ok(pc.rank_state_said(pc.keyword_fit.nospace("가격은 네이버 쇼핑 평균보다 낮습니다. 리뷰에서는 포장이 돋보입니다.")),
   "L2(7차 · 대가): 한 칸 안의 다른 문장에 있어도 「어디서」와 「돋보인다」가 함께 있으면 그 칸은 버린다")


class _CountClient(_FakeClient):
    def __init__(self, text):
        super().__init__(text)
        self.calls = 0

    def create(self, **kw):
        self.calls += 1
        return super().create(**kw)


def _copy_mode(val, fn):
    """PROPOSAL_RANK_UNKNOWN_COPY 를 잠깐 바꿔 놓고 fn 을 돌린다(끝나면 되돌린다)."""
    old_env = os.environ.get(pc.RANK_UNKNOWN_COPY_ENV)
    try:
        if val is None:
            os.environ.pop(pc.RANK_UNKNOWN_COPY_ENV, None)
        else:
            os.environ[pc.RANK_UNKNOWN_COPY_ENV] = val
        return fn()
    finally:
        if old_env is None:
            os.environ.pop(pc.RANK_UNKNOWN_COPY_ENV, None)
        else:
            os.environ[pc.RANK_UNKNOWN_COPY_ENV] = old_env


_ai6 = dict({"voc.killer": LIMIT6[0], "summary.problem": LIMIT6[1], "market.killer": LIMIT6[2], "diag.situation": LIMIT6[3]},
            **{"voc.hook1.use": "리뷰가 말하는 장점을 광고 문구로 옮깁니다."})
_txt6 = _json.dumps(_ai6, ensure_ascii=False)
_RULES7 = (None, "", "  ", "rules", " RULES ", "rule", "template", "off", "true", "abc", "filters", "no-filter")
_FILTER7 = ("filter", " FILTER ", "Filter", "ai", "on")
ok(all(_copy_mode(v, pc.rank_unknown_rules_only) for v in _RULES7) and not any(_copy_mode(v, pc.rank_unknown_rules_only) for v in _FILTER7),
   "L2(7차): 스위치 값 — 없거나 모르는 값은 「규칙 문장만」(기본)이고, filter(· ai · on)일 때만 AI 문장을 걸러 쓴다")
for _mode in (None, "rules", "abc"):
    _cl6 = _CountClient(_txt6)
    _gen6 = _copy_mode(_mode, lambda: pc.generate(f, client=_cl6))
    ok(_cl6.calls == 0 and _gen6["copy"] == c and _gen6["source"]["ai"] == [] and _gen6["source"]["template"] == sorted(c)
       and any("규칙 문장만" in p for p in _gen6["aiProblems"]),
       "L2(7차): 기본(· rules · 모르는 값)에서는 순위를 못 잰 제안서에 AI 를 부르지 않고 규칙 문장 그대로 나간다(돌려 말하기가 샐 길이 없다): %r" % (_mode,))
    # 화면 약속(#1807) — 순위를 못 재 규칙 문장만 쓴 제안서는 aiProblems 가 이 첫머리로 시작한다. 화면이 이 글자 그대로 「순위를 확인하지 못한 제안서라…」 안내를 고른다.
    #   이 글자를 바꾸면 화면(public/proposal/v3/deck.js warnings) 도 함께 바꾼다.
    ok(_gen6["aiProblems"][:1] and str(_gen6["aiProblems"][0]).startswith("순위 미확인 — 규칙 문장만 사용"),
       "화면 약속: 순위 미확인 · 규칙 문장만일 때 aiProblems 첫머리 「순위 미확인 — 규칙 문장만 사용」: %r" % (_gen6["aiProblems"],))
    _v6 = _copy_mode(_mode, lambda: pc.validate(_ai6, f))
    ok(_v6[0] == {} and sorted(k for k, _ in _v6[1]) == sorted(_ai6) and all(why == "순위 미확인 — 규칙 문장만" for _, why in _v6[1]),
       "L2(7차): 기본에서는 검사도 모든 칸을 버린다(AI 결과가 다른 길로 들어와도): %r" % (_mode,))
    _cl6k = _CountClient(_json.dumps({"voc.killer": "리뷰가 말하는 장점을 광고 문구로 옮깁니다."}, ensure_ascii=False))
    _gen6k = _copy_mode(_mode, lambda: pc.generate(fr, client=_cl6k))
    ok(_cl6k.calls == 1 and _gen6k["source"]["ai"] == ["voc.killer"],
       "L2(7차): 기본이어도 순위를 잰 제안서는 종전대로 AI 가 다듬는다: %r" % (_mode,))
# 인계 경로(enrich)에서도 같다 — 기본에서는 AI 호출 0 · 38칸이 규칙 문장 그대로.
_cl7e = _CountClient(_txt6)
_e7 = _copy_mode(None, lambda: pv.enrich(bundle(), client=_cl7e, fetch={}))
ok(_e7["facts"]["rank"]["status"] == "미확인" and _cl7e.calls == 0 and _e7["copy"] == pc.template(_e7["facts"])
   and _e7["copyMeta"]["source"]["ai"] == [] and len(_e7["copy"]) == 38,
   "L2(7차): 인계 경로(enrich) — 기본 설정에서 순위 미확인 제안서는 AI 호출 0 · 38칸 모두 규칙 문장")
_cl6f = _CountClient(_txt6)
_gen6f = _copy_mode("filter", lambda: pc.generate(f, client=_cl6f))
ok(_cl6f.calls == 1 and "voc.hook1.use" in _gen6f["source"]["ai"],
   "L2(7차): 「거르기」(filter)로 켜면 종전대로 AI 문장을 쓰고 거른다")
ok(dict(pc.validate({"voc.killer": "고객이 우리 상품을 찾지 못하고 있습니다."}, f)[1]).get("voc.killer") == "순위 언급"
   and "voc.hook2.t" in pc.validate({"voc.hook2.t": "눈에 띄는 향, 찾지 못했던 맛"}, f)[0],
   "L2(3차): voc.killer 는 리뷰 인용 칸이 아니다 — 인용 예외는 voc.hook* 만")
_ai3 = {"summary.problem": "현재 검색 순위 1등입니다.", "voc.killer": "고객이 우리 상품을 찾지 못하고 있습니다.",
        "market.killer": "현재 검색 유입량은 전혀 없습니다.", "diag.situation": "리뷰가 말하는 장점을 광고 문구로 옮깁니다."}
_gen3 = pc.generate(f, client=_FakeClient(_json.dumps(_ai3, ensure_ascii=False)))
ok(all(_gen3["copy"][k] == c[k] for k in ("summary.problem", "voc.killer", "market.killer")) and _gen3["source"]["ai"] == ["diag.situation"],
   "L2(3차): generate — 열린 칸에 쓴 직접 단정 자리에도 규칙 문장이 들어간다: %s" % _gen3["source"]["ai"])
ok(all("summary.problem" in pc.validate({"summary.problem": t}, fm)[0] for t in SAID3 if not any(ch.isdigit() for ch in t)),
   "L2(3차): 순위를 쟀으면 그 문장들은 종전처럼 통과한다")

# 상품명을 모르면 「상품명에 ○○가 없다」고 하지 않는다 · 상세 HTML 의 상품명을 쓴다
nn = bundle()
nn["productName"] = ""
fn = pf.build(nn)
ok(fn["product"]["name"] is None and fn["keywords"]["targetsMissingInName"] == [] and fn["flags"]["nameMissesTargets"] is False,
   "상품명 모름 — 처방 없음")
cn = pc.template(fn)
ok("상품명 앞" not in cn["summary.problem"] and not any("상품명 앞부분에" in cn["data.gap%d" % i] for i in (1, 2, 3)), "상품명 모름 — 「없다」 문장 없음")
ok(dict(pc.validate({"data.gap1": "상품명 앞부분에 검색량이 큰 '커피원두'가 포함되어 있지 않습니다"}, fn)[1]).get("data.gap1") == "상품명 단정",
   "상품명 모름 — AI 가 「없다」고 쓰면 버린다")
ok(all(dict(pc.validate({"data.gap1": t}, fn)[1]).get("data.gap1") == "상품명 단정"
       for t in ("상품명(example.test 기준)에 '커피원두'가 포함되어 있지 않습니다", "상품명 ver.2 에는 핵심 키워드가 빠져 있습니다"))
   and "data.gap1" in pc.validate({"data.gap1": "상세페이지에 스펙 표가 없습니다"}, fn)[0],
   "L2(7차): 상품명 단정도 문장을 나누지 않고 본다(사이에 주소의 점이 있어도 버린다 · 상품명 얘기가 아니면 살린다)")
# L2(8차) — 독립 확인 7차: 상품명 단정 검사는 순위와 상관없이 「상품명을 모를 때」 돈다(순위를 잰 제안서도 같다 — 조건 글에 「종전대로」라고 잘못 적었다).
#   7차부터 칸 전체에서 보므로 「상품명」 뒤의 **다른 문장**에 「없습니다」가 있어도 그 칸은 규칙 문장으로 돌아간다 — 대가(선언).
#   그 문장을 살리려고 문장을 나누면 주소의 점에서 갈려 새는 길이 다시 열린다(7차 L2). 상품명을 알면 이 검사는 돌지 않는다.
_NAME8 = "상품명은 상담 때 확인합니다. 추가 요청은 없습니다."


def _facts8(rank, name_known):
    bb = with_market(rank) if rank != "unknown" else bundle()
    if not name_known:
        bb["productName"] = ""
    return pf.build(bb)


def _name8(rank, name_known, text=_NAME8):
    good, bad = pc.validate({"data.gap1": text}, _facts8(rank, name_known))
    return "채택" if "data.gap1" in good else dict(bad).get("data.gap1")


ok(_facts8(12, False)["product"]["name"] is None and not pc.is_rank_unknown(_facts8(12, False)) and not pc.is_rank_unknown(_facts8(None, False))
   and pc.is_rank_unknown(_facts8("unknown", False)), "L2(8차): 시험 자료 — 순위 12위 · 500위까지 미노출 · 미확인, 상품명 모름")
ok(all(_copy_mode(mode, lambda r=r: _name8(r, False)) == "상품명 단정" for r in (12, None) for mode in (None, "rules", "filter"))
   and _copy_mode("filter", lambda: _name8("unknown", False)) == "상품명 단정",
   "L2(8차 · 선언한 대가): 상품명을 모르면 「상품명」 뒤 다른 문장의 「없습니다」에도 그 칸을 버린다 — 순위를 잰 제안서 · 거르기 설정 모두")
ok(all(_copy_mode(mode, lambda r=r: _name8(r, True)) == "채택" for r in (12, None) for mode in (None, "filter"))
   and all(_copy_mode(mode, lambda r=r: _name8(r, False, "상담 때 확인합니다. 추가 요청은 없습니다.")) == "채택" for r in (12, None) for mode in (None, "filter")),
   "L2(8차): 상품명을 알면 그 문장은 채택된다 · 상품명을 몰라도 「상품명」 얘기가 아니면 채택된다")
nn["htmlDetail"]["productName"] = "블렌드원두 1kg 당일로스팅 커피"
fn2 = pf.build(nn)
ok(fn2["product"]["name"] == "블렌드원두 1kg 당일로스팅 커피" and fn2["keywords"]["targetsMissingInName"] == ["커피원두"],
   "상세 HTML 상품명(og:title)을 쓴다: %s" % fn2["keywords"]["targetsMissingInName"])

# 통합검색 추이가 먼저 — 월별 13개월 · 요일(28일 평균)
st = bundle()
st["searchTrend"] = {
    "months": [{"month": "2025-11", "ratio": 100}, {"month": "2025-12", "ratio": 96.1}, {"month": "2026-01", "ratio": 91.5},
               {"month": "2026-02", "ratio": 73.2}, {"month": "2026-03", "ratio": 72.5}, {"month": "2026-04", "ratio": 64.8},
               {"month": "2026-05", "ratio": 68.4}, {"month": "2026-06", "ratio": 65.4}, {"month": "2026-07", "ratio": 70.1},
               {"month": "2026-08", "ratio": 76.5}, {"month": "2026-09", "ratio": 83.8}, {"month": "2026-10", "ratio": 83.5},
               {"month": "2026-11", "ratio": 92.6}],
    # 2026-11-16(월) ~ 12-13(일) — 일요일이 가장 많다
    "days": [{"date": "2026-11-%02d" % d, "ratio": 80 + (20 if (d - 16) % 7 == 6 else 0)} for d in range(16, 31)]
            + [{"date": "2026-12-%02d" % d, "ratio": 80 + (20 if (d + 14) % 7 == 6 else 0)} for d in range(1, 14)],
}
fs = pf.build(st)
ds = fs["datalab"]
ok(ds["monthsSource"] == "search" and len(ds["months"]) == 13 and ds["months"][0] == ["25.11", 100.0] and ds["months"][-1] == ["26.11", 92.6],
   "월별 = 통합검색 13개월 · 연도가 보이는 표기")
ok(ds["peakMonthNames"] == ["2025년 11월"], "가장 많은 달 이름")
ok(ds["weekdaySource"] == "search" and [d[0] for d in ds["weekday"]] == ["월", "화", "수", "목", "금", "토", "일"]
   and ds["peakDay"] == "일" and ds["weekday"][6][1] == 100.0 and ds["weekday"][0][1] == 80.0, "요일 = 28일 평균 · 가장 많은 요일 100")
cs = pc.template(fs)
ok("2025년 11월" in cs["timing.b"] and "검색은" in cs["timing.b"] and "일요일" in cs["persona.killer"], "문장도 통합검색 값으로")
st["searchTrend"]["days"] = st["searchTrend"]["days"][:9]
ok(pf.build(st)["datalab"]["weekdaySource"] == "shopping", "날이 모자라면 요일은 통합검색을 쓰지 않는다(쇼핑인사이트로)")

# 분류를 못 읽어 기본 분류로 잰 쇼핑인사이트는 쓰지 않는다 · 달 수가 모자란 추이도
dd = bundle()
dd["datalab"]["categoryDefaulted"] = True
dd["datalab"]["gender"] = {"male": 40, "female": 60}
fd = pf.build(dd)["datalab"]
ok(fd["months"] == [] and fd["weekday"] == [] and fd["gender"] is None and fd["categoryPopular"] == [] and fd["categoryDefaulted"] is True,
   "기본 분류로 잰 값은 통째로 비운다")
ok("수집되지 않았습니다" in pc.template(pf.build(dd))["timing.b"], "추이가 없으면 없다고 말한다")
# 독립 확인 3차 L4 — 지수가 전부 0 인 인기 목록은 받은 값이 아니다(종전 판이 못 받고도 지수 0 으로 채운 목록 · 다시 연 옛 분석)
z = bundle()
z["datalab"]["categoryKeywords"] = {"popular": [{"keyword": "원두1KG", "volume": 3980, "growth": 0, "currentIndex": 0},
                                                 {"keyword": "커피원두", "volume": 26340, "growth": 0, "currentIndex": 0}], "rising": []}
fz = pf.build(z)["datalab"]
ok(fz["categoryPopular"] == [] and fz["rising"] == [], "L4(3차): 지수가 전부 0 인 인기 목록은 싣지 않는다")
z["datalab"]["categoryKeywords"]["popular"][0]["currentIndex"] = 12.5
ok([p["keyword"] for p in pf.build(z)["datalab"]["categoryPopular"]] == ["원두1KG", "커피원두"], "L4(3차): 하나라도 지수가 있으면 받은 목록이다(0 인 줄도 그대로)")
ok(len(pf.build(bundle())["datalab"]["categoryPopular"]) == 6, "L4(3차): 지수 칸이 없는 옛 모양은 건드리지 않는다")
sp = bundle()
sp["datalab"]["trend"]["months"] = [{"label": "5월", "ratio": 100}, {"label": "9월", "ratio": 100}]
ok(pf.build(sp)["datalab"]["months"] == [] and pf.build(sp)["datalab"]["monthsSource"] is None, "달이 2개뿐인 추이는 추이로 보지 않는다(12/14 곰탕 5월·9월)")
dd["searchTrend"] = {"months": st["searchTrend"]["months"]}
ok(pf.build(dd)["datalab"]["monthsSource"] == "search", "기본 분류였어도 통합검색 월별은 쓴다")

# 관심 — 스토어 관심고객수(알림받기) · 상품 찜 수
it = bundle()
ok(pf.build(it)["interest"] is None and pf.build(it)["flags"]["hasInterest"] is False, "못 읽었으면 None")
it["htmlDetail"]["storeFans"] = 12345
it["htmlDetail"]["reviewData"]["wishCount"] = 0
ok(pf.build(it)["interest"] == {"storeFans": 12345, "wish": 0}, "관심고객수 · 찜 수(0 도 값)")
it["htmlDetail"]["storeFans"] = None
it["htmlDetail"]["reviewData"]["wishCount"] = 31
ok(pf.build(it)["interest"] == {"storeFans": None, "wish": 31}, "하나만 읽혀도 낸다")

# 상세 HTML 에서 읽기(표준 라이브러리 · 2026-12-15 운영 보관분 300건의 자리)
# 관심고객수 — **운영에서 확인한 자리 하나만** 읽는다(독립 확인 5차 L5). 그 밖은 모두 None 이다(틀린 값보다 빈 값).
#   읽는 자리: <div|li><span>관심고객수 12,345</span><div><button>(그림)<span>도움말</span></button> · 조상은 html·body·div·ul·li 뿐.
_ZW = chr(0x200b)
_ICON = '<svg viewBox="0 0 20 20"><circle cx="10" cy="10" r="9"></circle><path d="M9 9h2v5H9z"></path><rect x="9" y="6" width="2" height="2"></rect></svg>'


def _btn(inner='<span class="blind">도움말</span>', icon=_ICON):
    return '<div class="N"><button type="button">' + icon + inner + "</button></div>"


_BTN = _btn()


def _spot(text, parent="div", holder="span", after=_BTN, page="<html><head><title>t</title></head><body><div>%s</div></body></html>"):
    """운영 자리에 글 하나를 넣은 화면 — 한 군데만 바꿔 그 보호가 막는지 본다."""
    return page % ('<%s class="a"><%s class="b" style="c: d;">%s</%s>%s</%s>' % (parent, holder, text, holder, after, parent))


def _fans(h):
    return de.store_fans(h)


_FANS_READ = [
    (_spot("관심고객수 12,345"), 12345),                                             # 운영 자리 1 — div 의 첫 글(299건)
    ("<html><body><div><ul>%s</ul></div></body></html>" % _spot("관심고객수 12,345", parent="li", page="%s"), 12345),   # 운영 자리 2 — li 의 첫 글(272건)
    (_spot("관심고객수 <!-- -->12,345"), 12345),                                     # 글이 주석으로 갈린 것(27건)
    (_spot("관심고객수&nbsp;12,345"), 12345), (_spot("관심고객수 12345"), 12345), (_spot("관심고객수 0"), 0),
    (_spot("관심고객수 1,234,567"), 1234567), (_spot("관심고객수 1,234명"), 1234), (_spot("관심고객수 <!-- -->1,234<!-- -->명"), 1234),
    (_spot("\n  관심고객수\n  7\n"), 7), (_spot("관심고객수 7").upper(), 7),
    (_spot("관심고객수 7", after="\n <div>\n  <button>\n   " + _ICON + "\n   <span> 도움말 </span>\n  </button></div>"), 7),
    (_spot("관심고객수 7", after=_btn(icon="<svg><circle/><path/><rect/></svg>")), 7), (_spot("관심고객수 7", after=_btn(icon="<svg></svg>")), 7),
    (_spot("관심고<!-- -->객수 1,234,567"), 1234567), (_spot("관<!--a-->심고객수<!--b--> 7"), 7),        # 독립 확인 6차 — 라벨 한가운데 든 주석
    (_spot("관심고객수 1&#44;234"), 1234), (_spot("&#44288;심고객수 7"), 7),                               # 문자 참조는 푼다
    (_spot("관심고객수 5") + _spot("관심고객수 5", parent="li", page="<ul>%s</ul>"), 5),                             # 두 번 나오고 값이 같다
    ('<html><body><img src="a.png"><br><input type="hidden" value="1"><div><span>관심고객수 7</span>' + _BTN + "</div></body></html>", 7),   # 빈 태그는 조상이 아니다
    ('<div data-x="a>b" title="관심고객수 9"><span data-y=\'<b>\'>관심고객수 7</span>' + _BTN + "</div>", 7),                              # 속성 값은 글이 아니다
    ("<script>var t='<div><span>관심고객수 9</span>" + _BTN.replace("'", '"') + "</div>';</script>" + _spot("관심고객수 7"), 7),               # 스크립트 속 글자는 글이 아니다
]
ok(all(_fans(h) == v for h, v in _FANS_READ),
   "L5: 운영에서 확인한 자리는 읽는다: %s" % [(h[:90], _fans(h)) for h, v in _FANS_READ if _fans(h) != v])
ok(_fans("<p>알림받기</p>") is None and _fans("") is None and _fans(None) is None and _fans("관심고객수") is None, "관심고객수 — 없으면 None")
ok(_fans(_spot("관심고객수 50,000,000")) == 50000000 and _fans(_spot("관심고객수 50,000,001")) is None
   and _fans(_spot("관심고객수 99,999,999,999")) is None, "관심고객수 — 상식 밖 숫자는 버린다")
_FANS_APPROX = ["관심고객수 1.2만", "관심고객수 3천", "관심고객수 999+", "관심고객수 1만", "관심고객수 12k", "관심고객수 약 1,234",
                "관심고객수 1,2,3", "관심고객수 12,34", "관심고객수 12.5", "관심고객수 1,234,567.", "관심고객수 1,234,", "관심고객수 12 345",
                "관심고객수 1&nbsp;만", "관심고객수 1<!-- -->만", "관심고객수 1&#160;천", "관심고객수 1&#xA0;k", "관심고객수 1" + _ZW + "만",
                "관심고객수 1&#47564;", "관심고객수 999&plus;", "관심고객수 1만족", "관심고객수 123 만족도", "관심고객수 1만이 넘는 고객",
                "관심고객수 007", "관심고객수 0,123", "관심고객수 １２", "관심고객수 -5", "관심고객수" + _ZW + " 12", "관심고객수 12명 돌파",
                "목표 관심고객수 10,000", "스토어 관심고객수 10,000", "관심고객수", "관심고객수 명", "관심고객 12", "관심고객수: 12"]
ok(all(_fans(_spot(x)) is None for x in _FANS_APPROX),
   "L5: 그 자리의 글이 「관심고객수 + 온전한 정수」가 아니면 읽지 않는다(어림값 · 단위 · 앞뒤 글 · 0 으로 시작 · 안 보이는 글자): %s"
   % [x for x in _FANS_APPROX if _fans(_spot(x)) is not None])
_FANS_SPLIT = ["관심고객수 <b>1,234,</b>567",                                        # 독립 확인 5차 — 1,234 로 읽던 것
               "관심고객수 <b>1</b>만", "관심고객수 <b>12</b>,345", "관심고객수 <b>12</b><b>345</b>", "관심고객수 <em>999</em><sup>+</sup>",
               "관심고객수 <b>12,345</b> 명", "관심고객수 <b>123</b>", "<b>관심고객수</b> 123", "<b>관심고객수 123</b>", "관심고객수 123<b>만</b>",
               "관심고객수 123<br>", "관심고객수 12<wbr>345", "관심고객수 1<b>" + _BTN + "</b>"]
ok(all(_fans(_spot(x)) is None for x in _FANS_SPLIT),
   "L5: span 안에 글 말고 태그가 있으면 읽지 않는다(숫자가 태그로 나뉜 것 · 뒤에 글자 태그가 붙은 것): %s" % [x for x in _FANS_SPLIT if _fans(_spot(x)) is not None])
_FANS_RUNON = ["<span>만</span>" + _BTN,                                             # 독립 확인 4차 — 화면에는 「1만」
               "만" + _BTN, " <b>만</b>명" + _BTN, "<em>.2만</em>" + _BTN, "<span>345</span>" + _BTN, "<sup>+</sup>" + _BTN, "345" + _BTN,
               "<br>" + _BTN, "<a href='#'>더보기</a>" + _BTN, "<x-badge>만</x-badge>" + _BTN, "</div><div>" + _BTN.replace("<div", "<p").replace("</div>", "</p>"),
               "",                                                                    # 단추가 없다
               "<span>+ 알림받기</span>", "<button>+ 알림받기</button>",                 # 독립 확인 5차 — 운영에 없는 모양이라 읽지 않는다(선언한 것)
               "<div>만</div>", "<div>도움말</div>", "<button>도움말</button>", "<span><button>도움말</button></span>", "<p><button>도움말</button></p>",
               "<div><span>도움말</span></div>", "<div><a>도움말</a></div>", "<div><div><button>도움말</button></div></div>",
               _btn("만"), _btn("만 도움말"), _btn("345"), _btn("도움말 2천"), _btn("<b>2천</b>도움말"), _btn("알림받기"), _btn("+ 알림받기"),   # 단추 안의 첫 글이 「도움말」이 아니다
               _btn("공유하기"), _btn(""), "<div><button></button></div>도움말", "<div><button></button><span>도움말</span></div>",
               _btn("<script>도움말</script>만"), _btn("<template>도움말</template>"), _btn("<span>도움</span><span>말</span>")]
ok(all(_fans(_spot("관심고객수 1", after=x)) is None for x in _FANS_RUNON),
   "L5: 글 다음에 바로 div · button 이 열리고 그 단추가 「도움말」 단추가 아니면 읽지 않는다: %s"
   % [x[:60] for x in _FANS_RUNON if _fans(_spot("관심고객수 1", after=x)) is not None])
_FANS_ELSEWHERE = [_spot("관심고객수 7", holder=h) for h in ("p", "div", "b", "a", "em", "strong", "td", "dd", "li", "del", "s", "label", "option")] + [
    _spot("관심고객수 7", parent=p_) for p_ in ("p", "td", "span", "a", "section", "dd", "ul", "b", "del", "form", "label", "button")] + [
    "<%s>%s</%s>" % (w, _spot("관심고객수 7", page="%s"), w) for w in ("del", "s", "a", "table", "section", "form", "template", "select", "noscript",
                                                                       "textarea", "p", "span", "svg", "details", "dialog", "x-card")] + [
    "<del/>" + _spot("관심고객수 7", page="%s"),                                      # 「/>」는 닫는 표시가 아니다 — del 이 열린 채다
    "<table><tr><td>" + _spot("관심고객수 7", page="%s") + "</td></tr></table>",
    "<div><b>전일</b><span>관심고객수 7</span>" + _BTN + "</div>", "<div>누적 <span>관심고객수 7</span>" + _BTN + "</div>",   # 그 칸의 첫 글이 아니다
    "<div><img src='a.png'><span>관심고객수 7</span>" + _BTN + "</div>", "<div><span>증감</span><span>관심고객수 7</span>" + _BTN + "</div>",
    "<div><span>관심고객수</span> <em>7</em>" + _BTN + "</div>", "<dl><dt>관심고객수</dt><dd>123</dd></dl>" + _BTN,          # 라벨과 숫자가 다른 태그
    "<table><tr><th>관심고객수</th><td>123</td></tr></table>", "<ul><li>관심고객수</li><li>123</li></ul>",
    '<img alt="<div><span>관심고객수 7</span>' + _BTN.replace('"', "'") + '</div>">',                                       # 속성 값 속
    "<!-- " + _spot("관심고객수 7", page="%s") + " -->", "<![CDATA[" + _spot("관심고객수 7", page="%s") + "]]>",
    "<script>" + _spot("관심고객수 7", page="%s") + "</script>", "<style>" + _spot("관심고객수 7", page="%s") + "</style>",
    '{"t":"<div><span>관심고객수 12,345<\\/span><div><button><span>도움말<\\/span><\\/button><\\/div><\\/div>"}',
    "관심고객수 12,345</span>" + _BTN, "<span>관심고객수 7</span>" + _BTN, "<div><span>관심고객수 7</span></div>",
    _spot("관심고객수 5") + _spot("관심고객수 6"),                                    # 값이 서로 다르다
    _spot("관심고객수 5") + _spot("관심고객수 6", parent="li", page="<ul>%s</ul>"),
]
ok(all(_fans(h) is None for h in _FANS_ELSEWHERE),
   "L5: 다른 태그 · 다른 칸 · 다른 조상 · 속성/주석/스크립트 속 · 값이 서로 다른 것은 읽지 않는다: %s" % [h[:100] for h in _FANS_ELSEWHERE if _fans(h) is not None])
ok(_fans("<div><span/>관심고객수 7</span>" + _BTN + "</div>") == 7, "L5: 「<span/>」는 브라우저처럼 열린 span 으로 본다")
# L5(7차) — 독립 확인 6차: 단추 안의 그림 설명(<desc>도움말</desc>)을 단추 글로 읽었다(화면에 보이는 글은 「구매하기」).
#   단추 안은 운영에서 본 모양 그대로여야 한다 — 그림(svg · 도형 태그만 · 글 없음) → span 하나(보이는 글 하나) → 단추 닫힘.
_FANS_BUTTON7 = [
    _btn('<span>구매하기</span>', icon="<svg><desc>도움말</desc></svg>"),               # 독립 확인 6차 — 456명이 실리던 것
    _btn('<span>구매하기</span>', icon="<svg><title>도움말</title><circle></circle></svg>"), _btn('<span>구매하기</span>', icon="<svg><text>도움말</text></svg>"),
    _btn('<span>도움말</span>', icon="<svg><desc>x</desc></svg>"), _btn('<span>도움말</span>', icon="<svg>도움말</svg>"),
    _btn('<span>도움말</span>', icon="<svg><g><circle></circle></g></svg>"),               # 운영에 없는 도형 태그
    _btn("<span>도움말</span>", icon=""), _btn("도움말", icon=""), _btn("도움말"), _btn("<b>도움말</b>"), _btn("<span><i>도움말</i></span>"),
    _btn("<span>도움말</span><span>구매하기</span>"), _btn("<span>도움</span><span>말</span>"), _btn("<span>도움말</span>구매하기"),
    _btn("구매하기<span>도움말</span>"), _btn("<span>도움말 구매하기</span>"), _btn("<span>구매하기</span>"), _btn("<span></span>"), _btn(""),
    _btn("<span>도움말</span>", icon=_ICON + _ICON), _btn("<span>도움말</span>" + _ICON, icon=""), _btn("<span>도움말</span><img src='a.png'>"),
    _btn("<span hidden>도움말</span>"), _btn('<span hidden="">도움말</span>'), _btn("<span>도움말</span>").replace("<button", "<button hidden"),
    _btn("<span>도움말</span>").replace('<div class="N">', '<div class="N" hidden>'), _btn("<span>도움<!-- -->말</span><script>x</script>"),
    _btn("<span>도움말</span>", icon="<svg><g/></svg>"), _btn("<span>도움말</span>", icon="<svg><desc/></svg>"), _btn("<span>도움말</span>", icon="<svg><path/>도움말</svg>"),
    _btn("<span>도움말</span>", icon="<svg><path/><use/></svg>"), _btn("<span>도움말</span>", icon="<svg/><svg/>"),
]
ok(all(_fans(_spot("관심고객수 456", after=x)) is None for x in _FANS_BUTTON7),
   "L5(7차): 단추 안이 운영 모양(그림 → span 하나 → 「도움말」)이 아니면 읽지 않는다: %s"
   % [x[:80] for x in _FANS_BUTTON7 if _fans(_spot("관심고객수 456", after=x)) is not None])
# 단추를 감싼 것이 div 가 아니거나 · 단추가 아닌 다른 태그면 그 자리가 아니다(안의 모양이 같아도).
_INNER7 = _ICON + '<span class="blind">도움말</span>'
_FANS_WRAP7 = ["<p><button>" + _INNER7 + "</button></p>", "<span><button>" + _INNER7 + "</button></span>", "<section><button>" + _INNER7 + "</button></section>",
               "<li><button>" + _INNER7 + "</button></li>", "<div><a href='#'>" + _INNER7 + "</a></div>", "<div><a href='#'>" + _INNER7 + "</button></a></div>",
               "<div><label>" + _INNER7 + "</button></label></div>", "<button><button>" + _INNER7 + "</button></button>", "<div><div>" + _INNER7 + "</button></div></div>",
               "<button>" + _INNER7 + "</button>", "<div><i></i><button>" + _INNER7 + "</button></div>", "<div>알림 <button>" + _INNER7 + "</button></div>"]
ok(all(_fans(_spot("관심고객수 456", after=x)) is None for x in _FANS_WRAP7),
   "L5(7차): 단추를 감싼 태그가 div 가 아니거나 단추가 아니면 읽지 않는다(안의 모양이 같아도): %s"
   % [x[:60] for x in _FANS_WRAP7 if _fans(_spot("관심고객수 456", after=x)) is not None])
ok(_fans(_spot("관심고객수 7", after=_btn("<span>도움<!-- -->말</span>"))) == 7 and _fans(_spot("관심고객수 7", after=_btn("<span>\n 도움말\n</span>"))) == 7,
   "L5(7차): 단추 글도 파서가 준 글로 본다(주석은 걷고 · 앞뒤 공백은 뗀다)")
# L5(8차) — 독립 확인 7차: 도형 12개짜리 **같은 그림**을 <path/> 로 쓰면 읽고 <path></path> 로 쓰면 못 읽었다(토막 수를 24개로 끊어 세었고, 줄여 쓴 태그는 한 토막 · 여닫아 쓴 태그는 두 토막이었다).
#   그림(svg) 안에서 「/>」로 줄여 쓴 태그와 여닫아 쓴 태그는 같은 태그다 — 도형이 몇 개든 두 표기의 결과가 같아야 한다.
_SHAPES8 = (("<path/>", "<path></path>"), ('<path d="M0 0"/>', '<path d="M0 0"></path>'), ("<circle/><path/><rect/>", "<circle></circle><path></path><rect></rect>"),
            ("<circle r='1' /><rect/>", "<circle r='1'></circle><rect></rect>"), ("<PATH/><Rect />", "<PATH></PATH><Rect></Rect>"), ("<path/><path></path>", "<path></path><path/>"))
_COUNTS8 = (0, 1, 4, 11, 12, 13, 40, 400)


def _fans8(shapes):
    return _fans(_spot("관심고객수 12,345", after=_btn(icon="<svg>" + shapes + "</svg>")))


_bad8 = [(a, n, _fans8(a * n), _fans8(b * n)) for a, b in _SHAPES8 for n in _COUNTS8 if not (_fans8(a * n) == _fans8(b * n) == 12345)]
ok(not _bad8, "L5(8차): 그림 안의 도형은 몇 개든 · 「<path/>」로 줄여 쓰든 여닫아 쓰든 같은 값을 읽는다: %s" % _bad8[:4])
ok(_fans(_spot("관심고객수 12,345", after=_btn(icon="<svg/>"))) == 12345 == _fans(_spot("관심고객수 12,345", after=_btn(icon="<svg></svg>"))),
   "L5(8차): 그림 태그 자신을 줄여 쓴 것(<svg/>)도 빈 그림과 같다")


def _toks8(h):
    t = de._Tokens()
    t.feed(h)
    t.close()
    return [x[:2] for x in t.toks]


ok(_toks8("<svg><path/><circle r='1'/><rect /></svg>") == _toks8("<svg><path></path><circle r='1'></circle><rect></rect></svg>")
   == [("S", "svg"), ("S", "path"), ("E", "path"), ("S", "circle"), ("E", "circle"), ("S", "rect"), ("E", "rect"), ("E", "svg")]
   and _toks8("<math><mi/></math>") == _toks8("<math><mi></mi></math>"),
   "L5(8차): 그림 · 수식 안에서 줄여 쓴 태그와 여닫아 쓴 태그는 같은 토막이 된다")
ok(_toks8("<div/><span/>글</span>") == [("S", "div"), ("S", "span"), ("T", "글"), ("E", "span")]
   and _toks8("<svg><foreignObject><div/>글</div></foreignObject></svg>")[2:5] == [("S", "div"), ("T", "글"), ("E", "div")]
   and _toks8("<svg><desc><b/>글</b></desc></svg>")[2:5] == [("S", "b"), ("T", "글"), ("E", "b")]
   and _toks8("<svg><br/></svg>") == [("S", "svg"), ("S", "br"), ("E", "svg")],
   "L5(8차): 보통 HTML 태그의 「/>」는 종전처럼 보지 않는다(그림 안이라도 다시 HTML 로 읽는 자리 · 빈 태그는 그대로)")
# 선언한 한계 — 브라우저가 고쳐 읽는 표기(닫는 태그를 빼먹은 것)는 따라 하지 않는다. 원문에 적힌 대로 본다.
ok(_fans(_spot("관심고객수 7", page="<html><body><p></p><div>%s</div></body></html>")) == 7
   and _fans(_spot("관심고객수 7", page="<html><body><p><div>%s</div></body></html>")) is None,
   "L5(8차 · 선언한 한계): 닫지 않은 <p> 뒤의 자리는 브라우저 화면이 같아도 읽지 않는다(원문의 조상에 p 가 남는다) — 이 줄이 깨지면 조건 글의 한계 문장도 함께 고친다")
_FANS_HIDDEN7 = [_spot("관심고객수 7").replace('<span class="b"', '<span hidden class="b"'), _spot("관심고객수 7").replace('<div class="a"', '<div class="a" hidden'),
                 _spot("관심고객수 7").replace("<body><div>", "<body><div hidden>"), _spot("관심고객수 7").replace("<body>", "<body hidden=hidden>"),
                 _spot("관심고객수 7").replace("<html>", "<html hidden>")]
ok(all(_fans(h) is None for h in _FANS_HIDDEN7) and _fans(_spot("관심고객수 7").replace("<body><div>", '<body><div aria-hidden="true" data-hidden="1">')) == 7,
   "L5(7차): hidden 속성이 붙은 태그 안의 글은 읽지 않는다(이름만 비슷한 속성은 상관없다): %s" % [h[:80] for h in _FANS_HIDDEN7 if _fans(h) is not None])
ok(_fans(_spot("관심고객수 １２３")) is None and _fans(_spot("관심고객수 1２3")) is None and _fans(_spot("관심고객수 ١٢٣")) is None
   and _fans(_spot("관심고" + _ZW + "객수 7")) is None and _fans(_spot("관심고&#8203;객수 7")) is None,
   "L5(7차): 숫자는 0~9 만 읽는다 · 안 보이는 글자가 라벨에 끼면 읽지 않는다(선언)")
ok(_fans("<p>" + "가" * 5000 + "</p>") is None and _fans("<div><span>관심 고객 수 7</span>" + _BTN + "</div>") is None
   and _fans("<div><span>관심고객 7</span>" + _BTN + "</div>") is None,
   "L5(7차): 미리 거르지 않고 파서가 준 글로만 본다(라벨이 「관심고객수」 그대로가 아니면 None)")
ok(_fans("x" * (de.MAX_HTML_CHARS + 1) + _spot("관심고객수 7")) is None and _fans("<p>" + "가" * 300000 + "</p>" + _spot("관심고객수 7")) == 7,
   "L5: 너무 큰 HTML 은 읽지 않는다")
ok(de.product_name('<meta property="og:title" content="[예시] 한우 곰탕 500g &amp; 3팩 : 예시상점">') == "[예시] 한우 곰탕 500g & 3팩", "상품명 — og:title 앞부분")
ok(de.product_name('<meta content="곰탕 : 예시상점" property="og:title">') == "곰탕", "상품명 — 속성 순서가 바뀌어도")
ok(de.product_name('<meta property="og:title" content="예시상점">') == "" and de.product_name("") == "", "상품명 — 구분이 없으면 쓰지 않는다")
src_cr = open(os.path.join(HERE, "..", "naver_crawler.py"), encoding="utf-8").read()
ok('"storeFans": _detail_extras.store_fans(html)' in src_cr and '"productName": _detail_extras.product_name(html)' in src_cr, "상세 진단 결과에 관심고객수·상품명 가산")
ok('"storeFans": result.get("storeFans")' in src_main and '"productName": result.get("productName")' in src_main, "상세 진단 응답에 실어 보낸다")

# 서버가 더 받아 붙이기(enrich fetch) — 통합검색 · 분류 모름일 때 쇼핑인사이트 다시 받기
calls = []


skips = []


def _fake_datalab(kw, c1, c2, c3, rel, skip=()):
    calls.append((kw, c1, c2, c3, [r["keyword"] for r in rel][:2]))
    skips.append(tuple(skip))
    return {"gender": {"male": 45, "female": 55}, "trend": {"months": [{"label": "%d월" % m, "ratio": m * 5} for m in range(1, 13)]}}


FETCH = {"search_months": lambda kw: {"months": st0["months"]}, "search_days": lambda kw: None, "datalab": _fake_datalab}
st0 = {"months": [{"month": "2026-%02d" % m, "ratio": m * 8.0} for m in range(1, 12)]}
e_in = bundle()
e_in["datalab"]["categoryDefaulted"] = True
e1 = pv.enrich(e_in, api_key="", fetch=FETCH)
ok(e1["searchTrend"]["months"] == st0["months"] and "days" not in e1["searchTrend"], "통합검색 월별을 받아 붙인다(일별은 못 받으면 빈 채)")
ok(calls == [("블렌드원두", "식품", "음료", "커피", ["커피원두", "아라비카커피"])], "분류 모름 → 상세페이지 분류로 다시 받는다: %s" % calls)
ok(e1["datalab"].get("categoryRefilled") == "식품" and "categoryDefaulted" not in e1["datalab"]
   and e1["facts"]["datalab"]["gender"] == {"male": 45.0, "female": 55.0} and e1["facts"]["datalab"]["monthsSource"] == "search",
   "다시 받은 값으로 재료를 만든다")
ok("categoryDefaulted" in e_in["datalab"] and "searchTrend" not in e_in, "받은 자료(payload)는 고치지 않는다")
ok(skips == [("trend",)], "통합검색에서 받은 월별 추이는 쇼핑인사이트에서 또 받지 않는다(요일은 못 받았으니 받는다): %s" % skips)
calls.clear()
e_unknown = pv.enrich(e_in, api_key="", fetch=dict(FETCH, category_known=lambda c1: False))
ok(calls == [] and e_unknown["datalab"].get("categoryDefaulted") is True and "categoryRefilled" not in e_unknown["datalab"]
   and e_unknown["facts"]["datalab"]["categoryDefaulted"] is True and e_unknown["facts"]["datalab"]["gender"] is None,
   "코드로 바꿀 수 없는 분류 — 다시 받지 않고 「기본 분류로 쟀다」 표시를 그대로 둔다")
e_known = pv.enrich(e_in, api_key="", fetch=dict(FETCH, category_known=lambda c1: c1 == "식품"))
ok(len(calls) == 1 and e_known["datalab"].get("categoryRefilled") == "식품", "코드로 바꿀 수 있는 분류는 다시 받는다")
src_dl = open(os.path.join(HERE, "..", "datalab.py"), encoding="utf-8").read()
ok("def category_known(" in src_dl and "return _match_category_code(cat1_name) or \"50000008\"" in src_dl
   and '"category_known": _dl.category_known' in src_main, "분류 코드를 못 찾으면 기본값이라는 것을 서버가 가려 넘긴다")
calls.clear()
e2 = pv.enrich(bundle(), api_key="", fetch=FETCH)
ok(calls == [] and e2["facts"]["datalab"]["peakDay"] == "수", "분류를 읽은 분석은 쇼핑인사이트를 다시 받지 않는다")


def _boom(*a):
    raise RuntimeError("x")


e3 = pv.enrich(e_in, api_key="", fetch={"search_months": _boom, "search_days": _boom, "datalab": _boom})
ok(e3.get("facts") and "searchTrend" not in e3 and e3["facts"]["datalab"]["months"] == [], "더 받기가 실패해도 제안서 재료는 나온다(그 칸만 비움)")
ok(pv.enrich(bundle(), api_key="").get("facts"), "fetch 없이도 종전처럼 돈다")

# SEO 진단 — 상품명·순위를 못 받은 채 계산된 점수(2026-12-14)
sb = bundle()
sb["advertiser"]["market_data_available"] = False
sb["advertiser"]["ranking"] = {"current_rank": None, "total_searched": 0}
sb["advertiser"]["competitor_comparison"] = {"items": [], "stats": {}}
sb["screen"]["seo"] = {"scores": {"total": 29, "detail": {"title_length": 0, "current_rank": None}},
                       "suggestions": ["상품명이 너무 짧습니다. 핵심 키워드와 속성을 추가하세요.",
                                       "200위 내 미노출 — 키워드 재설정 또는 상품명 최적화가 필요합니다.",
                                       "리뷰 수가 부족합니다. 구매 후기 이벤트나 포토리뷰 유도를 추천합니다."]}
fs = pf.build(sb)
ok(fs["seo"] == {"score": 29, "label": "개선 필요", "partial": ["상품명", "순위"],
                 "suggestions": ["리뷰 수가 부족합니다. 구매 후기 이벤트나 포토리뷰 유도를 추천합니다."]},
   "SEO: 상품명·순위를 못 받았으면 「너무 짧다」·「미노출」 문장을 싣지 않는다: %s" % fs["seo"])
cs = pc.template(fs)
ok("SEO 진단은 29점입니다." in cs["diag.bottleneck"] and "개선 필요" not in cs["diag.bottleneck"], "SEO: 빠진 값으로 계산된 점수에는 등급을 달지 않는다")
ok({why for _, why in pc.validate(cs, fs)[1]} <= {"순위 미확인 칸"}, "SEO: 그 문장도 검사를 통과한다(잠긴 칸 말고는 걸리지 않는다): %s" % pc.validate(cs, fs)[1])
sm = with_market(rank=12)
sm["screen"]["seo"] = {"scores": {"total": 62, "detail": {"title_length": 31, "current_rank": 12}},
                       "suggestions": ["상품명이 너무 길면 가독성이 떨어집니다. 50자 이내를 권장합니다."]}
fm2 = pf.build(sm)
ok("partial" not in fm2["seo"] and fm2["seo"]["suggestions"] == ["상품명이 너무 길면 가독성이 떨어집니다. 50자 이내를 권장합니다."]
   and "SEO 진단은 62점(보통)입니다." in pc.template(fm2)["diag.bottleneck"], "SEO: 상품명·순위를 받았으면 종전 그대로")
sn = with_market()
sn["screen"]["seo"] = {"scores": {"total": 40, "detail": {"title_length": 20}},
                       "suggestions": ["200위 내 미노출 — 키워드 재설정 또는 상품명 최적화가 필요합니다."]}
ok(pf.build(sn)["seo"]["suggestions"] == ["200위 내 미노출 — 키워드 재설정 또는 상품명 최적화가 필요합니다."] and "partial" not in pf.build(sn)["seo"],
   "SEO: 찾아봤는데 없는 것(미노출)은 그대로 말한다")
old_seo = bundle()
old_seo["screen"]["seo"] = {"scores": {"total": 31}, "suggestions": [{"text": "상품명이 너무 짧습니다. 핵심 키워드와 속성을 추가하세요."}]}
ok(pf.build(old_seo)["seo"]["suggestions"] == [] and "상품명" not in (pf.build(old_seo)["seo"].get("partial") or []),
   "SEO: 진단 상세(상품명 글자 수)가 없으면 「짧습니다」를 싣지 않는다(근거가 없다) · 「상품명 없이 계산」 표시는 붙이지 않는다")
old_m = with_market()
old_m["screen"]["seo"] = {"scores": {"total": 41}, "suggestions": ["200위 내 미노출 — 키워드 재설정 또는 상품명 최적화가 필요합니다."]}
ok(pf.build(old_m)["seo"] == {"score": 41, "label": "보통", "suggestions": ["200위 내 미노출 — 키워드 재설정 또는 상품명 최적화가 필요합니다."]},
   "SEO: 진단 상세가 없어도 순위를 쟀으면(미노출) 종전 그대로")
old_u = bundle()
old_u["advertiser"]["market_data_available"] = False
old_u["advertiser"]["ranking"] = {"current_rank": None, "total_searched": 0}
old_u["advertiser"]["competitor_comparison"] = {"items": [], "stats": {}}
old_u["screen"]["seo"] = {"scores": {"total": 41}, "suggestions": ["200위 내 미노출 — 키워드 재설정 또는 상품명 최적화가 필요합니다."]}
ok(pf.build(old_u)["seo"] == {"score": 41, "label": "보통", "suggestions": [], "partial": ["순위"]},
   "SEO: 순위를 못 쟀으면 진단 상세가 없어도 「미노출」 문장은 싣지 않는다(안 잰 것을 없다고 하지 않는다)")

# ── L6 — SEO 조언은 **서버가 만드는 열 가지 문장만** 싣는다(독립 확인 5차 · 글을 읽어 뜻을 가리지 않는다) ──
MISS200 = pf.SEO_RANK_MISS_ADVICE
SHORT = pf.SEO_SHORT_NAME_ADVICE
REVIEW = "리뷰 수가 부족합니다. 구매 후기 이벤트나 포토리뷰 유도를 추천합니다."
KW = f["main"]["keyword"]
KWADV = "상품명에 '%s' 키워드를 포함시키세요." % KW
PRICE = "경쟁 상품 대비 가격이 35% 높습니다. 가격 조정을 검토하세요."


def _seo_at(sugs, rank=None, depth=None, unknown=False, title_length=20):
    """순위 상태를 정해 SEO 조언을 넣은 제안서 값 — rank=12(노출) · depth=N(N위까지 찾아본 미노출) · unknown=True(순위 미확인)."""
    b = bundle() if unknown else (with_market(rank=rank) if rank else with_market())
    if not unknown and not rank:
        b["advertiser"]["ranking"] = {"current_rank": None, "page_number": None, "total_searched": depth}
    b["screen"]["seo"] = {"scores": {"total": 41, "detail": {"title_length": title_length}}, "suggestions": list(sugs)}
    return pf.build(b)


l6 = with_market(rank=12)
l6["screen"]["seo"] = {"scores": {"total": 41}, "suggestions": [MISS200, REVIEW]}
f6 = pf.build(l6)
ok(f6["rank"]["status"] == "노출" and f6["rank"]["rank"] == 12, "L6 준비: 제안서 순위는 노출 12위")
ok(f6["seo"]["suggestions"] == [REVIEW] and f6["seo"].get("partial") == ["순위"],
   "L6: 순위가 12위인데 SEO 문장이 「200위 내 미노출」이면 싣지 않고, 점수가 순위 없이 계산됐다고 알린다: %s" % f6["seo"])
ok("미노출" not in json.dumps(f6["seo"], ensure_ascii=False) and not any("미노출" in v for v in pc.template(f6).values() if isinstance(v, str)),
   "L6: 순위가 잡힌 제안서 어디에도 「미노출」이 남지 않는다")
l6d = with_market(rank=12)
l6d["screen"]["seo"] = {"scores": {"total": 62, "detail": {"title_length": 31, "current_rank": 12}}, "suggestions": [MISS200]}
ok(pf.build(l6d)["seo"] == {"score": 62, "label": "보통", "suggestions": [], "partial": ["순위"]},
   "L6: 진단 상세가 있어도 순위와 어긋난 「미노출」 문장은 싣지 않는다")
f6s = _seo_at([MISS200, REVIEW], depth=80)
ok(f6s["rank"] == {"status": "미노출", "rank": None, "page": None, "searched": 80}, "L6 준비: 80위까지만 찾아본 미노출")
ok(f6s["seo"]["suggestions"] == [REVIEW] and "partial" not in f6s["seo"],
   "L6: 80위까지만 봤으면 「200위 내 미노출」은 싣지 않는다(본 것보다 넓게 말하지 않는다): %s" % f6s["seo"])
ok(_seo_at([MISS200], depth=5)["seo"]["suggestions"] == [] and _seo_at([MISS200], depth=199)["seo"]["suggestions"] == []
   and _seo_at([MISS200], depth=None)["seo"]["suggestions"] == [],
   "L6: 찾아본 깊이가 200위에 못 미치거나 깊이를 모르면 싣지 않는다(5 · 199 · 모름)")
l6k = with_market()
l6k["advertiser"]["ranking"] = {"current_rank": None, "page_number": None, "total_searched": 80, "searched_depth": 200}
l6k["screen"]["seo"] = {"scores": {"total": 41, "detail": {"title_length": 20}}, "suggestions": [MISS200]}
ok(pf.build(l6k)["seo"]["suggestions"] == [MISS200] and _seo_at([MISS200], depth=500)["seo"]["suggestions"] == [MISS200]
   and "partial" not in _seo_at([MISS200], depth=500)["seo"],
   "L6: 200위 이상 찾아본 미노출이면 「200위 내 미노출」은 그대로 싣는다")
ok(_seo_at([MISS200, REVIEW], unknown=True)["rank"]["status"] == "미확인"
   and _seo_at([MISS200, REVIEW], unknown=True)["seo"]["suggestions"] == [REVIEW] and _seo_at([MISS200, REVIEW], unknown=True)["seo"].get("partial") == ["순위"],
   "L6: 순위 미확인이면 「200위 내 미노출」은 싣지 않고 순위 없이 계산됐다고 알린다")
ok(pf._seo(l6["screen"]) == {"score": 41, "label": "보통", "suggestions": [REVIEW], "partial": ["순위"]}
   and pf._seo(l6["screen"], rank={"status": "미노출", "searched": 200})["suggestions"] == [MISS200, REVIEW]
   and pf._seo(l6["screen"], rank={"status": "이상한 값", "searched": 500})["suggestions"] == [REVIEW],
   "L6(6차): 순위 사실값을 안 줬거나 모르는 상태면 「200위 내 미노출」을 싣지 않는다(모르면 싣지 않는다)")

# 서버가 만드는 문장은 순위 상태와 상관없이 그대로 — 「검색 노출에 유리」·「노출 순위가 개선」은 일반 조언이고, 키워드 문장은 이 분석의 키워드로 견준다.
PLAIN = list(pf.SEO_ADVICE) + [KWADV, PRICE]
STATES = [dict(unknown=True), dict(rank=12), dict(depth=80), dict(depth=200)]
_kept = lambda sugs, **st: [x for x in sugs if x in sum((_seo_at([x], **st)["seo"]["suggestions"] for _ in (0,)), [])]
ok(all(_seo_at([x], **st)["seo"]["suggestions"] == [x] for x in PLAIN for st in STATES),
   "L6(5차): 그대로 싣는 문장 8가지 × 순위 상태 4가지 — 모두 실린다: %s"
   % [(x, st) for x in PLAIN for st in STATES if _seo_at([x], **st)["seo"]["suggestions"] != [x]])
ok(all("partial" not in _seo_at([x], rank=12)["seo"] and "partial" not in _seo_at([x], depth=80)["seo"] for x in PLAIN),
   "L6(5차): 그대로 싣는 문장 때문에 「순위 없이 계산」 표시가 붙지 않는다")
ok(all(_seo_at([SHORT], title_length=n_, **st)["seo"]["suggestions"] == [SHORT] for st in STATES for n_ in (1, 9, 14))
   and all(_seo_at([SHORT, REVIEW], rank=12, title_length=n_)["seo"]["suggestions"] == [REVIEW] for n_ in (0, 15, 20, 61, None, "짧음", -3))
   and _seo_at([SHORT, REVIEW], rank=12, title_length=0)["seo"].get("partial") == ["상품명"]
   and "partial" not in _seo_at([SHORT, REVIEW], rank=12, title_length=20)["seo"],
   "L6(6차): 「상품명이 너무 짧습니다」는 진단이 본 상품명이 1~14자일 때만 싣는다(서버가 그 문장을 만드는 조건 그대로)")
QUOTED = "합성'노출계"
bq = with_market(rank=12)
bq["keyword"] = QUOTED
bq["screen"]["seo"] = {"scores": {"total": 41, "detail": {"title_length": 20}},
                       "suggestions": ["상품명에 '%s' 키워드를 포함시키세요." % QUOTED, KWADV, "상품명에 '다른말' 키워드를 포함시키세요."]}
fq = pf.build(bq)
ok(fq["main"]["keyword"] == QUOTED and fq["seo"]["suggestions"] == ["상품명에 '%s' 키워드를 포함시키세요." % QUOTED] and "partial" not in fq["seo"],
   "L6(5차): 키워드 문장은 이 분석의 키워드일 때만 싣는다 — 키워드에 따옴표·「노출」이 들어 있어도 실리고, 다른 키워드의 문장은 싣지 않는다: %s" % fq["seo"])
ok(pf._seo_advice_kind(" 상품명에  '%s'  키워드를 포함시키세요. " % KW.upper(), KW) == "plain" and pf._seo_advice_kind(KWADV) is None
   and pf._seo_advice_kind(KWADV, "") is None and pf._seo_advice_kind("상품명에 '' 키워드를 포함시키세요.", "") is None,
   "L6(5차): 견줄 때 공백 · 대소문자만 무시한다 · 키워드를 모르면 키워드 문장을 알아보지 못한다")
ok(pf._seo_advice_kind("경쟁 상품 대비 가격이 20% 높습니다. 가격 조정을 검토하세요.") == "plain"
   and pf._seo_advice_kind("경쟁 상품 대비 가격이 많이 높습니다. 가격 조정을 검토하세요.") is None
   and pf._seo_advice_kind("경쟁 상품 대비 가격이 35% 높습니다. 가격 조정을 검토하세요. 현재 3위입니다.") is None,
   "L6(5차): 가격 문장은 숫자만 바뀐다(뒤에 글이 붙으면 서버 문장이 아니다)")
# L6(7차) — 독립 확인 6차: 서버는 int((price_ratio-1)*100) 을 적는다(price_ratio > 1.2). 0~9 만 쓴 20 이상의 정수이고 위쪽 끝은 없다.
_PRICE7 = "경쟁 상품 대비 가격이 %s%% 높습니다. 가격 조정을 검토하세요."
_PRICE7_OK = ["20", "21", "35", "99", "100", "999999", "1000900", "12345678901"]       # 1000900 — 내 가격 10,010,000원 · 평균 1,000원
_PRICE7_NO = ["035", "３５", "0", "5", "19", "00", "020", "1,000", "35.5", "-35", "+35", "3 5", "٣٥", "३५", "35 ", "", "삼십오", "1e3"]
ok(all(pf._seo_advice_kind(_PRICE7 % v) == "plain" for v in _PRICE7_OK) and not [v for v in _PRICE7_NO if pf._seo_advice_kind(_PRICE7 % v)],
   "L6(7차): 가격 문장의 숫자는 서버가 적는 꼴만 받는다(0~9 · 0 으로 시작하지 않음 · 20 이상 · 띄어 쓰지 않음 · 위쪽 끝 없음): %s"
   % (([v for v in _PRICE7_OK if pf._seo_advice_kind(_PRICE7 % v) != "plain"], [v for v in _PRICE7_NO if pf._seo_advice_kind(_PRICE7 % v)]),))
ok(pf._seo_advice_kind(_PRICE7 % " 35") == "plain", "L6(7차): 낱말 사이 띄어쓰기만 다른 것은 서버 문장으로 본다(숫자와 퍼센트 기호 사이 · 숫자 한가운데는 아니다)")
_m7 = re.search(r'f"경쟁 상품 대비 가격이 \{int\(\(price_ratio-1\)\*100\)\}% 높습니다\. 가격 조정을 검토하세요\."', src_main)
ok(_m7 is not None and "if price_ratio > 1.2 and avg_comp_price > 0:" in src_main and "price_ratio = round(my_price / avg_comp_price, 2)" in src_main
   and int((1.21 - 1) * 100) == 20 and int((round(10010000 / 1000, 2) - 1) * 100) == 1000900,
   "L6(7차): 서버가 가격 숫자를 만드는 식이 그대로다(바뀌면 받는 꼴도 함께 고친다) — 가장 작은 값 20 · 예 1000900")
# 서버가 만들지 않는 문장은 뜻이 무엇이든 싣지 않는다 — 순위를 말하든 · 뜻을 뒤집든 · 순위와 상관없든. 「순위 없이 계산」 표시도 붙이지 않는다.
OTHER = ["40위 내 미노출이 아닙니다. 상품명을 점검하세요.",                    # 독립 확인 5차 — 「미노출」 뒤에 뜻을 뒤집는 말
         "구매 페이지에 상품명과 교환 기한을 안내하세요.",                       # 독립 확인 5차 — 순위 얘기가 아닌 조언(서버 문장이 아니다)
         "상품명에서 브랜드를 찾을 수 없습니다.", "200위 안에 나오지 않습니다.", "검색해도 상품이 나오지 않습니다.", "현재 12위입니다.",
         "첫 페이지 미노출 — 상품명 점검", "1,000위 내 미노출 — 상품명 점검", "상위 200위권 미노출 — 상품명 점검", "TOP 200 미노출 — 상품명 점검",
         "검색 결과 미노출 — 상품명을 다듬어 주세요.", "리뷰를 더 모으면 좋습니다.",
         MISS200 + " 지금은 1위입니다.", MISS200.replace("200위", "100위"), MISS200.rstrip("."), REVIEW.rstrip("."), REVIEW + "!",
         "특수문자 사용을 줄이면 검색 노출에 유리합니다. 현재 검색 결과 맨 위에 있습니다."]
ok(all(_seo_at([x, REVIEW], **st)["seo"]["suggestions"] == [REVIEW] and "partial" not in _seo_at([x, REVIEW], **st)["seo"]
       for x in OTHER for st in STATES[1:]),
   "L6(5차): 서버가 만들지 않는 문장은 싣지 않고 표시도 붙이지 않는다(노출 · 미노출 80 · 미노출 200): %s"
   % [(x, st) for x in OTHER for st in STATES[1:] if _seo_at([x, REVIEW], **st)["seo"]["suggestions"] != [REVIEW] or "partial" in _seo_at([x, REVIEW], **st)["seo"]])
ok(all(_seo_at([x, REVIEW], unknown=True)["seo"]["suggestions"] == [REVIEW] for x in OTHER),
   "L6(5차): 순위 미확인 제안서에도 서버가 만들지 않는 문장은 싣지 않는다")
ok(_seo_at(list(pf.SEO_ADVICE), rank=12)["seo"]["suggestions"] == list(pf.SEO_ADVICE)[:4]
   and _seo_at([{"text": REVIEW}, {"text": "모르는 문장"}, None, "", 7], rank=12)["seo"]["suggestions"] == [REVIEW],
   "L6(5차): 네 줄까지 · 옛 모양({'text': …})도 같은 규칙 · 빈 값은 건너뛴다")
# 서버 문장과 이 목록이 어긋나면 배포 전에 여기서 알린다 — main.py 의 「개선 제안」 구간을 읽어 견준다.
_main_src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "main.py"), encoding="utf-8").read()
_blk = _main_src[_main_src.index("# --- 개선 제안 ---"):]
_blk = _blk[:_blk.index("데이터 신뢰 등급")]
_made = re.findall(r'suggestions\.append\(f?"((?:[^"\\]|\\.)*)"\)', _blk)
_made = [x.replace("{req.keyword}", KW).replace("{int((price_ratio-1)*100)}", "35") for x in _made]
ok(len(_made) == 10 and _blk.count("suggestions.append(") == 10 and not [x for x in _made if "{" in x],
   "L6(5차): 서버(main.py)가 만드는 SEO 조언은 열 가지다(늘거나 바뀌면 제안서 쪽 목록도 고친다): %s" % len(_made))
_kinds = [pf._seo_advice_kind(x, KW) for x in _made]
ok(None not in _kinds and _kinds.count("rank") == 1 and _kinds.count("short") == 1 and _kinds.count("plain") == 8
   and sorted(_made) == sorted(list(pf.SEO_ADVICE) + [SHORT, MISS200, KWADV, PRICE]),
   "L6(5차): 서버가 만드는 열 가지를 제안서 쪽이 모두 알아본다(그대로 8 · 짧은 상품명 1 · 미노출 1): %s" % [x for x, k in zip(_made, _kinds) if k is None])


# L3(9차) — 독립 확인 8차: 판정기는 글자 폭을 맞춰 보는데, 그 결과를 **고르는 쪽**(이 파일의 재료 함수들)은 원문 그대로 견줬다.
#   ② 메인 '합성패딩２０'(전각) — 분류 인기 키워드의 '합성패딩２０' 이 「맞지 않는 말」이 됐다(8차에서 뒤집힌 것 · 메인 자신인지 보는 대조의 한쪽만 폭을 맞췄다).
#   ③ 관련어 '라면스텐냄비20cm' · '라면스텐냄비20㎝' 가 공략 키워드 두 줄로 나갔고, 상품명이 이미 '라면스텐냄비20cm' 인데 '…20㎝' 를 넣으라고 했다.
#   키워드끼리 같은 말인지는 판정기와 같은 열쇠(kwkey)로 본다 — 직원 화면 응답(/api/keywords/fit)도 같은 함수를 쓴다. 화면에 보이는 글자는 바꾸지 않는다.
import keyword_fit as _kf9   # noqa: E402
from datetime import datetime as _dt9   # noqa: E402
_NOW9 = _dt9(2026, 12, 15)
_CM9 = chr(0x339D)   # '㎝' 한 글자


def _rel9(*kws):
    return {"related_keywords": [{"keyword": k, "totalVolume": 1200 - i, "monthlyPcQcCnt": 600, "monthlyMobileQcCnt": 600 - i, "compIdx": "낮음"}
                                 for i, k in enumerate(kws)]}


def _b9(main, name, kws, cat=None, popular=None):
    b_ = {"v3": True, "keyword": main, "productName": name, "related": _rel9(*kws)}
    if cat:
        b_["htmlDetail"] = {"reviewData": {"category": cat}}
    if popular:
        b_["datalab"] = {"categoryKeywords": {"popular": [{"keyword": k, "currentIndex": 50 - i, "volume": 100} for i, k in enumerate(popular)]}}
    return b_


def _api9(b_):
    """직원 화면 응답(/api/keywords/fit)이 하는 그대로 — make_gate → gate_rows(_keyword_rows) → pick_targets."""
    gate = pf.make_gate(b_, now=_NOW9)
    rows, exc = pf.gate_rows(pf._keyword_rows(b_.get("related")), gate)
    return [r["keyword"] for r in rows], [r["keyword"] for r in pf.pick_targets(rows, b_.get("keyword") or "")], [(r["keyword"], r["reason"]) for r in exc]


# ① 문장 부호의 폭 — 재료 단계까지 올라가서도 같다
_p9a, _p9b = _api9(_b9("사각냄비", "사각/냄비", ["냄비"])), _api9(_b9("사각냄비", "사각／냄비", ["냄비"]))
ok(_p9a == _p9b == (["냄비"], ["냄비"], []) and _api9(_b9("사각냄비", "사각，냄비", ["냄비"])) == _p9a,
   "L3(9차): 상품명의 빗금 · 쉼표를 전각으로 적어도 직원 화면 응답의 공략 키워드가 같다: %s / %s" % (_p9a, _p9b))
_c9 = [_api9(_b9("합성컵", "합성컵", ["라면합성컵"], cat=c)) for c in ("스포츠/레저 > 합성식품", "스포츠／레저 > 합성식품", "스포츠/레저 ＞ 합성식품", "스포츠／레저＞합성식품")]
ok(all(x == (["라면합성컵"], ["라면합성컵"], []) for x in _c9), "L3(9차): 분류 경로의 빗금 · 꺾쇠를 전각으로 적어도 같다: %s" % _c9)
# ② 메인 키워드 자신 — 분류 인기 키워드의 fit
_f9 = pf.build(_b9("합성패딩２０", "합성패딩", [], popular=["합성패딩２０", "합성패딩20", "합성 패딩 20", "합성패딩"]), now=_NOW9)
_pop9 = [(p_["keyword"], p_["fit"]) for p_ in _f9["datalab"]["categoryPopular"]]
ok(_pop9 == [("합성패딩２０", True), ("합성패딩20", True), ("합성 패딩 20", True), ("합성패딩", False)],
   "L3(9차): 메인 키워드와 같은 말은 어느 표기로 적혀 있어도 맞는 말이다(원문 그대로인 첫 줄이 「맞지 않는 말」이 되지 않는다 · 표기는 바꾸지 않는다): %s" % _pop9)
_f9h = pf.build(_b9("합성패딩20", "합성패딩", [], popular=["합성패딩２０", "합성패딩20"]), now=_NOW9)
ok([p_["fit"] for p_ in _f9h["datalab"]["categoryPopular"]] == [True, True], "L3(9차): 메인을 반각으로 적어도 같다")
# ③ 같은 규격 두 줄 · 상품명에 이미 있는 말
_b9c = _b9("스텐 냄비 20" + _CM9, "스텐 냄비", ["라면스텐냄비20cm", "라면스텐냄비20" + _CM9])
_a9c, _f9c = _api9(_b9c), pf.build(_b9c, now=_NOW9)
ok(_a9c[0] == ["라면스텐냄비20cm"] and _a9c[1] == ["라면스텐냄비20cm"]
   and [r["keyword"] for r in _f9c["keywords"]["targets"]] == ["라면스텐냄비20cm"]
   and [r["keyword"] for r in _f9c["keywords"]["groups"]["buy"]] == ["라면스텐냄비20cm"] and _f9c["keywords"]["groups"]["method"] == [],
   "L3(9차): 폭만 다른 같은 관련어는 한 줄이다(직원 화면 응답 · 제안서 공략 키워드 · 확장 갈래) — 먼저 들어온 표기가 남는다: %s / %s"
   % (_a9c, [r["keyword"] for r in _f9c["keywords"]["targets"]]))
_rows9 = pf._keyword_rows(_rel9("라면 냄비", "라면냄비", "ＲＡＭＥＮ 냄비", "ramen냄비", "Ramen 냄비", "라면냄비 20" + _CM9, "라면냄비20cm", "라면냄비 30cm"))
ok([r["keyword"] for r in _rows9] == ["라면 냄비", "ＲＡＭＥＮ 냄비", "라면냄비 20" + _CM9, "라면냄비 30cm"],
   "L3(9차): 관련어 중복 빼기 — 공백 · 대소문자 · 폭만 다른 것은 같은 말이고, 치수가 다른 것은 다른 말이다: %s" % [r["keyword"] for r in _rows9])
_f9d = pf.build(_b9("스텐 냄비 20" + _CM9, "라면스텐냄비20cm", ["라면스텐냄비20" + _CM9]), now=_NOW9)
_f9e = pf.build(_b9("스텐 냄비 20cm", "라면스텐냄비 ２０" + _CM9, ["라면스텐냄비20cm"]), now=_NOW9)
_f9n = pf.build(_b9("스텐 냄비 20cm", "스텐냄비 20cm", ["라면스텐냄비20cm"]), now=_NOW9)
ok([r["keyword"] for r in _f9d["keywords"]["targets"]] == ["라면스텐냄비20" + _CM9] and _f9d["keywords"]["targetsMissingInName"] == []
   and _f9d["flags"]["nameMissesTargets"] is False and _f9e["keywords"]["targetsMissingInName"] == []
   and _f9n["keywords"]["targetsMissingInName"] == ["라면스텐냄비20cm"] and _f9n["flags"]["nameMissesTargets"] is True,
   "L3(9차): 상품명에 이미 있는 말(폭만 다름)은 넣으라고 하지 않는다 · 정말 없는 말은 종전대로 적는다: %s / %s / %s"
   % (_f9d["keywords"]["targetsMissingInName"], _f9e["keywords"]["targetsMissingInName"], _f9n["keywords"]["targetsMissingInName"]))
# 고르는 함수를 따로 불러도 같다 — 메인 키워드 빼기 · 이미 쓴 말 빼기 · 정보 탐색어 표지 · 상품명 앞 30자
_r9 = lambda k, total=100, comp="낮음": {"keyword": k, "total": total, "comp": comp, "golden": False}   # noqa: E731
ok([r["keyword"] for r in pf.pick_targets([_r9("합성패딩20"), _r9("합성 패딩 ２０"), _r9("합성패딩 xl")], "합성패딩２０")] == ["합성패딩 xl"],
   "L3(9차): 공략 키워드에서 메인 키워드 자신은 어느 표기로든 뺀다")
_g9 = pf.group_keywords([_r9("냄비20cm", 300), _r9("냄비20" + _CM9, 200), _r9("냄비２０ｃｍ", 150), _r9("합성패딩20", 120), _r9("편수냄비", 100)], [_r9("냄비20cm", 300)], "합성패딩２０")
ok([r["keyword"] for r in _g9["buy"]] == ["냄비20cm"] and [r["keyword"] for r in _g9["method"]] == ["편수냄비"],
   "L3(9차): 확장 갈래 — 공략 키워드 · 메인 키워드와 표기만 다른 말은 다른 갈래에 다시 나가지 않는다: %s" % [r["keyword"] for r in _g9["method"]])
ok(all(pf.is_info_keyword(k) for k in ("냄비 best", "냄비 BEST", "냄비 Best", "냄비 ＢＥＳＴ", "냄비 추천", "냄비추천"))
   and not any(pf.is_info_keyword(k) for k in ("스텐 냄비", "편수냄비 20cm")),
   "L3(9차 · 10차에 고침): 정보 탐색어 표지는 폭 · 대소문자를 맞춘 글에서 찾는다(공백도 뗀다 — 10차 줄에서 따로 본다)")
_n9a, _n9b = _CM9 * 20 + " 사각냄비", "cm" * 20 + " 사각냄비"
ok(pf.name_keyword_head(_n9a) == pf.name_keyword_head(_n9b) == "cm" * 15 and pf.name_keyword_head("ＡＢＣ 냄비", 5) == "abc 냄" and pf.name_keyword_head(None) == "",
   "L3(9차): 상품명 앞 30자는 글자 폭을 맞춘 글에서 센다 — 같은 상품명을 '㎝' 로 적든 'cm' 로 적든 같은 자리에서 끊긴다")
ok(pf.kwkey(" 라면 냄비 ２０" + _CM9) == "라면냄비20cm" == _kf9.kw_key("라면냄비20CM") and pf.nospace(" ２０ ｃｍ ") == "２０ｃｍ",
   "L3(9차): 키워드 열쇠(kwkey)는 판정기의 꼴과 같다 · 문장 대조용 nospace 는 종전대로 폭을 건드리지 않는다")

# 구조 — 키워드를 원문 꼴(nospace)로 견주는 자리가 다시 생기면 이 시험이 묻는다. nospace 는 서버가 만든 문장(SEO 조언)에만 쓴다.
_src9 = open(os.path.join(os.path.dirname(os.path.abspath(pf.__file__)), "proposal_facts.py"), encoding="utf-8").read().splitlines()
_use9, _def9 = [], "(모듈)"
for _ln in _src9:
    _m = re.match(r"(?:def|class)\s+(\w+)", _ln)
    if _m:
        _def9 = _m.group(1)
    elif _ln and not _ln[0].isspace() and not _ln.startswith(("#", ")", "]", "}")):
        _def9 = "(모듈)"
    if "nospace(" in _ln and not _ln.lstrip().startswith(("#", "def nospace")):
        _use9.append((_def9, _ln.strip()[:60]))
_ALLOW9 = {"_seo_advice_kind", "(모듈)"}   # 10차: 금지어 목록(banned_keys)도 열쇠로 담는다
ok(_use9 and {d for d, _ in _use9} <= _ALLOW9 and all("SEO" in l or d != "(모듈)" for d, l in _use9),
   "L3(9차 · 구조 · 10차에 좁힘): proposal_facts 에서 nospace 를 쓰는 자리는 SEO 조언 대조뿐이다: %s" % sorted({d for d, _ in _use9}))
ok("main_ns" not in "\n".join(_src9), "L3(9차 · 구조): 「메인 키워드와 같다」는 대조를 밖에서 따로 하지 않는다(Gate.is_main 한 곳)")


# 제안서 재료 전체 — 입력의 표기(폭 · 호환 단위 글자 · 대소문자 · 키워드의 공백)만 바꿔도 결과가 같다(열쇠로 견줌).
def _wide9(t):
    return "".join(chr(0x3000) if ch == " " else (chr(ord(ch) + 0xFEE0) if "!" <= ch <= "~" else ch) for ch in t)


def _unit9(t):
    for a_, b_ in (("cm", chr(0x339D)), ("kg", chr(0x338F)), ("ml", chr(0x3396))):
        t = t.replace(a_, b_)
    return t


def _sig9(b_):
    f_ = pf.build(b_, now=_NOW9)
    kw_ = f_["keywords"]
    return (_api9(b_)[2] and [(pf.kwkey(k), w) for k, w in _api9(b_)[2]] or [], [pf.kwkey(k) for k in _api9(b_)[1]],
            [pf.kwkey(r["keyword"]) for r in kw_["targets"]], {g: [pf.kwkey(r["keyword"]) for r in v] for g, v in kw_["groups"].items()},
            [pf.kwkey(k) for k in kw_["targetsMissingInName"]], [(pf.kwkey(p_["keyword"]), p_["fit"]) for p_ in f_["datalab"]["categoryPopular"]],
            f_["flags"]["nameMissesTargets"])


_BASES9 = [("사각냄비", "사각,냄비 (20cm) [스텐]", "생활/건강 > 주방용품 > 냄비/솥", ["스텐냄비", "사각냄비 20cm", "라면 사각냄비"], ["냄비 20cm"]),
           ("합성컵", "합성컵", "스포츠/레저 > 합성식품", ["라면합성컵", "합성컵 500ml"], ["합성컵"]),
           ("스텐 냄비 20cm", "스텐 냄비", None, ["라면스텐냄비20cm", "스텐냄비 2kg", "스텐 냄비 best", "스텐냄비 추천"], ["스텐냄비20cm", "스텐 냄비 20cm"]),
           ("베이글", "플레인 베이글 6개입", "식품 > 빵 > 식빵/베이글", ["베이글빵", "플레인베이글", "베이글 6개입", "크림치즈베이글", "당근마켓 베이글", "코스트코"], ["베이글", "베이글빵"]),
           ("곰탕", "한우 곰탕 500g/2팩", "식품 > 축산물 > 가공식품", ["닭곰탕", "한우곰탕 500g", "사리곰탕", "곰탕 2팩", "곰탕 레시피"], ["곰탕", "닭곰탕", "한우 곰탕"]),
           ("abc 원두 1kg", "ABC Coffee 원두 1kg (홀빈/분쇄)", "식품 > 커피 > 원두커피", ["abc원두", "원두 1kg", "홀빈 원두", "abc coffee"], ["원두커피"])]
_FN9 = (_wide9, _unit9, str.upper)
_diff9 = []
for _m9, _n9, _c9_, _r9_, _p9 in _BASES9:
    _base9 = _sig9(_b9(_m9, _n9, _r9_, cat=_c9_, popular=_p9))
    for _fn in _FN9:
        for _where, _bb in (("메인", _b9(_fn(_m9), _n9, _r9_, cat=_c9_, popular=_p9)), ("상품명", _b9(_m9, _fn(_n9), _r9_, cat=_c9_, popular=_p9)),
                            ("분류", _b9(_m9, _n9, _r9_, cat=_c9_ and _fn(_c9_), popular=_p9)), ("관련어", _b9(_m9, _n9, [_fn(k) for k in _r9_], cat=_c9_, popular=_p9)),
                            ("인기어", _b9(_m9, _n9, _r9_, cat=_c9_, popular=[_fn(k) for k in _p9])),
                            ("모두", _b9(_fn(_m9), _fn(_n9), [_fn(k) for k in _r9_], cat=_c9_ and _fn(_c9_), popular=[_fn(k) for k in _p9])),
                            ("두 표기 함께", _b9(_m9, _n9, _r9_ + [_fn(k) for k in _r9_], cat=_c9_, popular=_p9))):
            if _sig9(_bb) != _base9:
                _diff9.append((_m9, _fn.__name__, _where))
ok(not _diff9, "L3(9차): 입력의 표기만 바꾸면(전각 · 호환 단위 글자 · 대문자 · 두 표기를 함께 넣기) 직원 화면 응답과 제안서 재료가 같다: %s" % _diff9[:8])
ok(any(_sig9(_b9(m, n, r, cat=c, popular=p))[0] for m, n, c, r, p in _BASES9) and all(_sig9(_b9(m, n, r, cat=c, popular=p))[2] for m, n, c, r, p in _BASES9),
   "L3(9차): 위 시험 줄에는 통과와 탈락이 함께 들어 있다(빈 통과 없음)")

# L3(10차) — 독립 확인 9차:
#   ① 9차에서 관련어 줄을 열쇠로 합치면서(먼저 들어온 표기만 남긴다) 두 번째 표기가 금지어 목록에서 빠졌다 — 그 표기로 쓴 AI 문장이 검사를 지나갔다
#      (탈락어 '합성냄비패딩AB' · '합성냄비패딩ＡＢ' 를 함께 받으면 뒤엣것으로 쓴 문장이 채택). 금지어도 열쇠로 본다 — 목록은 열쇠로 담고, 문장도 열쇠로 바꿔 찾는다.
#   ② 정보 탐색어 표지를 한쪽(proposal_facts.is_info_keyword)은 공백을 두고, 한쪽(keyword_fit.is_info_intent)은 떼고 찾았다 — 둘 다 열쇠에서 찾는다.
_A10, _B10 = "합성냄비패딩AB", "합성냄비패딩ＡＢ"
_WRITE10 = (_A10, _B10, "합성냄비패딩ab", "합성냄비패딩 AB", "합성 냄비 패딩 ＡＢ", "합성냄비패딩Ａb", "합성냄비패딩" + chr(0x3000) + "ａｂ")


def _f10(kws, rank=12, main="합성냄비", name="합성냄비"):
    bb = bundle() if rank == "unknown" else with_market(rank)
    bb.pop("datalab", None)
    bb["keyword"], bb["productName"], bb["related"] = main, name, _rel9(*kws)
    return pf.build(bb)


def _say10(f_, kw):
    good_, bad_ = pc.validate({"data.gap1": "%s를 광고 키워드로 활용하세요." % kw}, f_)
    return "채택" if "data.gap1" in good_ else str(dict(bad_).get("data.gap1"))


_SETS10 = ([_A10], [_B10], [_A10, _B10], [_B10, _A10])
_fs10 = [_f10(s_) for s_ in _SETS10]
_res10 = [(s_, w, f_["keywords"]["banned"], _say10(f_, w)) for s_, f_ in zip(_SETS10, _fs10) for w in _WRITE10]
ok(all(b_ == ["합성냄비패딩ab"] and r_ == "탈락 키워드 합성냄비패딩ab" for _, _, b_, r_ in _res10) and all(_say10(f_, "합성냄비") == "채택" for f_ in _fs10),
   "L3(10차): 탈락한 관련어는 받은 표기 · 받은 순서 · 문장에 적힌 표기와 무관하게 AI 문장에서 걸린다(금지어 목록은 열쇠 하나 · 메인 키워드 문장은 채택): %s"
   % [x for x in _res10 if x[3] != "탈락 키워드 합성냄비패딩ab"][:4])
ok(all(len(f_["keywords"]["excluded"]) == 1 and f_["keywords"]["excluded"][0]["keyword"] == s_[0] for s_, f_ in zip(_SETS10, _fs10)),
   "L3(10차): 화면에 보이는 탈락 줄은 9차 그대로 한 줄 · 먼저 들어온 표기(표기는 바꾸지 않는다 — 열쇠는 견줄 때만 쓴다)")
_fu10 = _f10([_B10, _A10], rank="unknown")
ok(pc.is_rank_unknown(_fu10) and _copy_mode("filter", lambda: [_say10(_fu10, w) for w in _WRITE10] == ["탈락 키워드 합성냄비패딩ab"] * len(_WRITE10)
                                            and _say10(_fu10, "합성냄비") == "채택")
   and _copy_mode(None, lambda: _say10(_fu10, _A10)) == "순위 미확인 — 규칙 문장만",
   "L3(10차): 순위를 못 잰 제안서도 같다 — 「거르기」로 켜면 어느 표기든 탈락 키워드로 걸리고, 기본값이면 AI 문장을 아예 쓰지 않는다")
_fa10 = _f10(["합성냄비 세트", _A10, "당근마켓 합성냄비"])
ok([t["keyword"] for t in _fa10["keywords"]["targets"]] == ["합성냄비 세트"]
   and all(_say10(_fa10, w) == "채택" for w in ("합성냄비 세트", "합성냄비세트", "합성냄비" + chr(0x3000) + "세트", "합성냄비", "합 성 냄 비 세 트"))
   and all(_say10(_fa10, w).startswith("탈락 키워드 ") for w in ("당근마켓 합성냄비", "당근마켓합성냄비", "당근 마켓 합성 냄비", _B10)),
   "L3(10차): 같은 묶음에서 — 공략 키워드는 어느 표기로 적어도 채택, 탈락 키워드는 어느 표기로 적어도 탈락")
ok(pf.banned_keys([{"keyword": _B10, "reason": "no_core"}, {"keyword": "합성냄비패딩 ab", "reason": "other_form"}, {"keyword": "냄비 효능", "reason": "info_intent"},
                   {"keyword": "ａ", "reason": "no_core"}, {"keyword": None, "reason": "no_core"}, {"keyword": "코스트코", "reason": "platform"}]) == ["합성냄비패딩ab", "코스트코"],
   "L3(10차): 금지어 목록(banned_keys)은 키워드 열쇠로 담는다 — 표기만 다른 것은 하나 · 정보 탐색어와 한 글자는 뺀다")
# 이미 저장된 제안서 — 금지어가 예전 꼴(공백만 뗀 글자 · 전각 그대로)로 들어 있어도 같은 열쇠로 읽는다(저장된 값은 고치지 않는다).
_fo10 = _copy.deepcopy(_fs10[0])
_fo10["keywords"]["banned"], _fo10["keywords"]["excluded"] = ["합성냄비패딩ＡＢ"], []
ok(pc._banned_keywords(_fo10) == ["합성냄비패딩ab"] and all(_say10(_fo10, w) == "탈락 키워드 합성냄비패딩ab" for w in _WRITE10),
   "L3(10차): 예전 꼴로 저장된 금지어도 문장 검사에서 같은 열쇠로 읽는다")

# 선언(10차) — 「허용 키워드 안에 글자로 든 탈락어는 금지어에서 뺀다」(종전 규칙 · 오탐 방지)도 열쇠로 본다.
#   종전(8 · 9차)에는 두 입력의 폭이 같은 때만 빠졌다(둘 다 반각 · 둘 다 전각). 폭이 서로 다르면 금지어로 남아, **공략 키워드를 그대로 적은 문장**이 탈락하고
#   탈락어를 다른 폭으로 적은 문장은 채택됐다(표기에 따라 갈림). 지금은 네 가지 모두 「둘 다 반각」일 때와 같다.
_EX10 = [("합성냄비AB", "냄비AB"), ("합성냄비AB", "냄비ＡＢ"), ("합성냄비ＡＢ", "냄비AB"), ("합성냄비ＡＢ", "냄비ＡＢ")]
_ex10 = []
for _t10, _x10 in _EX10:
    _fe10 = _f10([_t10, _x10])
    _ex10.append(([t["keyword"] for t in _fe10["keywords"]["targets"]], [(x["keyword"], x["reason"]) for x in _fe10["keywords"]["excluded"]],
                  _fe10["keywords"]["banned"], pc._banned_keywords(_fe10), [_say10(_fe10, w) for w in ("합성냄비AB", "합성냄비ＡＢ", "냄비AB", "냄비ＡＢ")]))
ok([(e[0], e[1]) for e in _ex10] == [([t], [(x, "no_core")]) for t, x in _EX10] and all(e[2] == ["냄비ab"] and e[3] == [] and e[4] == ["채택"] * 4 for e in _ex10),
   "선언(10차): 공략 키워드 안에 든 탈락어는 받은 표기와 무관하게 금지어에서 빠진다 — 공략 키워드를 적은 문장은 어느 표기든 채택: %s" % [e[2:] for e in _ex10][:2])

# 문장 검사까지 — 받은 표기와 문장에 적힌 표기를 바꿔도 「받느냐 버리느냐」가 같다(키워드가 같으면 결과가 같다).
def _wan10(t):
    return "".join(chr(ord(ch) + 0xFEE0) if ch.isascii() and ch.isalnum() else ch for ch in t)


def _nosp10(t):
    return t.replace(" ", "")


def _spread10(t):
    return " ".join(t.replace(" ", ""))


_NOTE10 = (_wide9, _wan10, _unit9, str.upper, _nosp10)
_WR10 = _NOTE10 + (_spread10,)
_BASES10 = [("합성냄비", "합성냄비", ["합성냄비패딩ab", "합성냄비ab", "냄비ab", "당근마켓 합성냄비", "합성냄비 세트"]),
            ("사각냄비", "사각/냄비 [스텐]", ["스텐냄비", "사각냄비 xl", "코스트코", "라면 사각냄비", "사각팬 ab"]),
            ("곰탕", "한우 곰탕 abc", ["닭곰탕", "한우곰탕 abc", "사리곰탕", "곰탕 xl", "abc 곰탕"])]
_diff10, _n10, _mix10 = [], 0, True
for _m10, _nm10, _r10 in _BASES10:
    _f0 = _f10(_r10, main=_m10, name=_nm10)
    _b0 = {pf.kwkey(k): _say10(_f0, k) for k in _r10 + [_m10]}
    _mix10 = _mix10 and "채택" in _b0.values() and any(v.startswith("탈락 키워드 ") for v in _b0.values()) and set(v.split(" ")[0] for v in _b0.values()) <= {"채택", "탈락"}
    _vars10 = [("받은 표기 " + fn.__name__, _f10([fn(k) for k in _r10], main=fn(_m10), name=_nm10)) for fn in _NOTE10]
    _vars10 += [("둘 함께 · 바꾼 것 먼저 " + fn.__name__, _f10([fn(k) for k in _r10] + _r10, main=_m10, name=_nm10)) for fn in _NOTE10]
    _vars10 += [("둘 함께 · 원래 먼저 " + fn.__name__, _f10(_r10 + [fn(k) for k in _r10], main=_m10, name=_nm10)) for fn in _NOTE10[:2]]
    _vars10 += [("상품명 전각", _f10(_r10, main=_m10, name=_wide9(_nm10))), ("순위 미확인", _f10([_wan10(k) for k in _r10] + _r10, rank="unknown", main=_m10, name=_nm10))]
    for _lb10, _fv10 in [("바탕", _f0)] + _vars10:
        for _k10 in _r10 + [_m10]:
            for _fw10 in _WR10:
                _n10 += 1
                if _say10(_fv10, _fw10(_k10)) != _b0[pf.kwkey(_k10)]:
                    _diff10.append((_m10, _lb10, _fw10.__name__, _k10))
ok(not _diff10 and _n10 > 1500, "L3(10차): 받은 관련어의 표기 · 순서와 문장에 적힌 표기를 바꿔도 문장 검사 결과가 같다(%d 문장): %s" % (_n10, _diff10[:6]))
ok(_mix10, "L3(10차): 위 시험 줄에는 채택과 탈락이 묶음마다 함께 들어 있다(빈 통과 없음)")

# ② 정보 탐색어 — 공백을 넣어 적든 붙여 적든 같은 키워드는 같은 결과다(판정기 · 재료 함수 모두 열쇠에서 찾는다).
_INFO10 = [("냄비 추천", True), ("냄비 만드는 법", True), ("냄비 Best", True), ("스텐 냄비", False), ("편수냄비 20cm", False), ("합성패딩 xl", False)]
ok(all(pf.is_info_keyword(k) is w and pf.is_info_keyword(_nosp10(k)) is w and pf.is_info_keyword(_spread10(k)) is w and pf.is_info_keyword(_wide9(k)) is w for k, w in _INFO10),
   "L3(10차): 정보 탐색어 표지는 키워드 열쇠에서 찾는다 — 공백 · 폭 · 대소문자를 어떻게 적어도 같은 결과")
# K1(2026-12-15 · 후속) — 낱말 사이에 걸쳐 생긴 표지. 10차에 「선언한 한계」로 두었던 것을 고쳤다(판정기 시험 test_keyword_fit 의 K1 과 한 벌).
#   표지가 메인 키워드의 앞 가장자리에 걸쳐 생긴 것이면('발효' + '능이버섯' → '효능' · '나비' + '교구' → '비교') 정보 탐색어가 아니다 — 공략 키워드가 된다.
#   근거는 공백이 아니라 메인 키워드가 놓인 자리다 — 띄어 적든 붙여 적든 · 어느 것을 먼저 받든 같다. 메인 키워드를 주지 않으면 종전 그대로(글자 겹침).
_EDGE11 = [("능이버섯", "능이버섯 500g", "발효 능이버섯"), ("능이버섯", "능이버섯 500g", "발효능이버섯"), ("교구", "원목 교구", "나비 교구"), ("교구", "원목 교구", "나비교구"),
           ("물회", "포항 물회", "생선 물회"), ("천일염", "신안 천일염", "절임배추 천일염")]
ok(all(pf.is_info_keyword(k) for _, _, k in _EDGE11[:4]) and [_kf9.is_info_intent(k) for _, _, k in _EDGE11[:2]] == [True, True]
   and not any(pf.is_info_keyword(k, m) or _kf9.is_info_intent(k, m) for m, _, k in _EDGE11),
   "K1: 메인 키워드 앞 가장자리에 걸쳐 생긴 표지는 정보 탐색어가 아니다(메인 키워드를 주지 않으면 종전 그대로): %s"
   % [(m, k) for m, _, k in _EDGE11 if pf.is_info_keyword(k, m)])
def _one11(m, n, k):
    # 직원 화면 응답에서 후보 하나가 어디로 갔나 — (통과했나, 공략 키워드인가, 탈락 사유)
    p_, t_, e_ = _api9(_b9(m, n, [k]))
    return ([pf.kwkey(x) for x in p_] == [pf.kwkey(k)], [pf.kwkey(x) for x in t_] == [pf.kwkey(k)], [r_ for _, r_ in e_])


ok(all(_one11(m, n, fn(k)) == (True, True, []) for m, n, k in _EDGE11 for fn in (str, _nosp10, _spread10, _wide9, _wan10)),
   "K1: 직원 화면 응답 — 걸쳐 생긴 표지의 후보는 통과하고 공략 키워드가 된다(띄어 적든 붙여 적든 · 폭이 달라도): %s"
   % [(k, fn.__name__, _one11(m, n, fn(k))) for m, n, k in _EDGE11 for fn in (str, _nosp10, _spread10, _wide9, _wan10) if _one11(m, n, fn(k)) != (True, True, [])][:3])
_two11 = [_api9(_b9("능이버섯", "능이버섯 500g", ks)) for ks in (["발효 능이버섯", "발효능이버섯"], ["발효능이버섯", "발효 능이버섯"])]
ok([(len(p_), len(t_), e_) for p_, t_, e_ in _two11] == [(1, 1, [])] * 2, "K1: 두 표기를 함께 받아도 · 어느 것을 먼저 받아도 한 줄 · 공략 키워드다: %s" % _two11)
# 제안서 재료 — 공략 키워드 · 「상품명에 넣을 말」에 들어가고, 정보 갈래 · 탈락 줄 · 문장 금지어에는 없다. 진짜 정보어는 그대로 정보 갈래다.
_fk11 = _f10(["발효 능이버섯", "능이버섯 효능", "발효 능이버섯 보관법", "능이버섯 라면", "발효능이버섯라면", "건조 능이버섯"], main="능이버섯", name="자연산 버섯 500g")
_kw11 = _fk11["keywords"]
ok([t["keyword"] for t in _kw11["targets"]] == ["발효 능이버섯", "건조 능이버섯"] and _kw11["targetsMissingInName"] == ["발효 능이버섯", "건조 능이버섯"]
   and [x["keyword"] for x in _kw11["groups"]["info"]] == ["능이버섯 효능"]
   and [(x["keyword"], x["reason"]) for x in _kw11["excluded"]] == [("능이버섯 효능", "info_intent"), ("발효 능이버섯 보관법", "other_variety"),
                                                                      ("능이버섯 라면", "other_form"), ("발효능이버섯라면", "other_variety")]
   and _kw11["banned"] == ["발효능이버섯보관법", "능이버섯라면", "발효능이버섯라면"] and _kw11["gate"]["version"] == 6,
   "K1: 제안서 재료 — '발효 능이버섯' 은 공략 키워드 · 상품명 처방에 들어가고, 진짜 정보어('…효능')는 정보 갈래, "
   "뒤에 꾸밈말이 붙은 '발효 능이버섯 보관법' · 다른 말이 붙은 '발효능이버섯라면' 은 살리지 않는다(종전 그대로 빠진다 · 사유도 종전 그대로): %s / %s / %s"
   % ([t["keyword"] for t in _kw11["targets"]], [(x["keyword"], x["reason"]) for x in _kw11["excluded"]], _kw11["banned"]))
ok(all(_say10(_fk11, w) == "채택" for w in ("발효 능이버섯", "발효능이버섯", "발 효 능 이 버 섯")) and _say10(_fk11, "발효능이버섯 라면").startswith("탈락 키워드 "),
   "K1: 문장 검사 — 살아난 공략 키워드를 적은 문장은 채택, 다른 형태로 빠진 말을 적은 문장은 탈락")
# K1-a · 조건 — 걸치지 않은 표지 · 메인 키워드보다 긴 표지 · 뒤 가장자리 · 앞말 한 글자는 종전 그대로 정보 탐색어다.
_KEEP11 = [("능이버섯", "능이버섯 효능"), ("교구", "교구 비교"), ("교구", "나비교구 추천"), ("교구", "나비교구 비교"), ("교구", "가격비교구매"), ("교구", "비교구매"),
           ("고추", "냉장고 추천"), ("기모", "후기모음"), ("기모", "기모원단 후기 모음"), ("기모", "상품 후기 모음"), ("집게", "고추 맛집게장"), ("능이버섯", "발효능이버섯라면"),
           ("능이버섯", "효능이버섯"), ("능이버섯", "국산 효능이버섯"), ("유모차이불", "유모차이불 차이"), ("이불", "따뜻한 이불 뜻"),
           ("교재", "학습지 비교 재구매"), ("교구", "나비 교구 제2철"), ("능이버섯", "모형산 국산 효능이버섯")]
ok(all(pf.is_info_keyword(fn(k), m) for m, k in _KEEP11 for fn in (str, _nosp10, _spread10, _wide9)),
   "K1-a: 진짜 정보어와 선언한 한계는 종전 그대로 정보 탐색어다: %s" % [(m, k) for m, k in _KEEP11 if not pf.is_info_keyword(k, m)])
# 독립 확인 1차(후속)의 재현 셋 — 직원 화면 응답 · 제안서 재료 모두 고치기 전과 같다(공략 키워드 · 상품명에 넣을 말에 들어가지 않는다).
_r11 = [_api9(_b9(m, n, [k])) for m, n, k in (("기모", "합성 기모원단", "기모원단 후기 모음"), ("물총풍선", "물총풍선", "풍선 물총풍선 물놀이 라면"),
                                               ("물회", "합성 물회", "생선 수제 물회"), ("물회", "합성 물회", "생선2개물회"))]
_fr11 = [_f10([k], main=m, name=n)["keywords"] for m, n, k in (("기모", "합성 기모원단", "기모원단 후기 모음"), ("물총풍선", "물총풍선", "풍선 물총풍선 물놀이 라면"),
                                                                 ("물회", "합성 물회", "생선 수제 물회"))]
ok(_r11 == [(["기모원단 후기 모음"], [], []), ([], [], [("풍선 물총풍선 물놀이 라면", "low_overlap")]), ([], [], [("생선 수제 물회", "low_overlap")]), ([], [], [("생선2개물회", "low_overlap")])]
   and [(len(k_["targets"]), k_["targetsMissingInName"], len(k_["groups"]["info"])) for k_ in _fr11] == [(0, [], 1), (0, [], 0), (0, [], 0)],
   "K1 · 재현 셋: '기모원단 후기 모음'(← 기모)은 정보 갈래 · '풍선 물총풍선 물놀이 라면' · '생선 수제 물회' 는 겹침 부족 — 고치기 전과 같다: %s / %s"
   % (_r11, [(len(k_["targets"]), k_["targetsMissingInName"], len(k_["groups"]["info"])) for k_ in _fr11]))
# 독립 확인 2차(후속)의 재현 넷 — 직원 화면 응답 · 제안서 재료 모두 고치기 전과 같다.
#   A '학습지 비교 재구매'(← 교재) · D '나비 교구 제2철'(← 교구)은 정보 갈래 · B '모형산 국산 효능이버섯' 은 정보 탐색어 · C '수동 제면기 국수 제면기' 는 공략 키워드.
_C12 = (("교재", "합성 학습지 교재", "학습지 비교 재구매"), ("능이버섯", "합성 능이버섯", "모형산 국산 효능이버섯"),
        ("제면기", "수동 제면기", "수동 제면기 국수 제면기"), ("교구", "합성 교구", "나비 교구 제2철"))
_r12 = [_api9(_b9(m, n, [k])) for m, n, k in _C12]
_fr12 = [(len(k_["targets"]), k_["targetsMissingInName"], len(k_["groups"]["info"])) for k_ in (_f10([k], main=m, name=n)["keywords"] for m, n, k in _C12)]
ok(_r12 == [(["학습지 비교 재구매"], [], []), (["모형산 국산 효능이버섯"], [], [("모형산 국산 효능이버섯", "info_intent")]),
            (["수동 제면기 국수 제면기"], ["수동 제면기 국수 제면기"], []), (["나비 교구 제2철"], [], [])]
   and _fr12 == [(0, [], 1), (0, [], 1), (1, ["수동 제면기 국수 제면기"], 0), (0, [], 1)],
   "K1 · 재현 넷(2차): 진짜 '비교' 는 정보 갈래 · 앞 글자가 떨어진 '효능' 은 정보 탐색어 · 메인 키워드가 두 번 나온 도구는 공략 키워드 — 고치기 전과 같다: %s / %s"
   % (_r12, _fr12))
# A3 · A4(독립 확인 1차 · 후속 2) — 직원 화면 응답 · 제안서 재료에서도 메인 키워드 안의 시즌어 · 떼고 붙어 생긴 메인 키워드 자리가 붙은 말 검사를 받는다.
_x12 = [_api9(_b9(m, n, [k])) for m, n, k in (("성탄 다이어트도시락", "합성 성탄 다이어트도시락", "성탄 다이어트도시락 라면"),
                                               ("성탄 다이어트도시락", "합성 성탄 다이어트도시락", "유아 성탄 다이어트도시락"),
                                               ("유모차이불", "합성 유모차 이불", "반려견 유모차 프리미엄 이불"))]
ok([(p_, t_, [r_ for _, r_ in e_]) for p_, t_, e_ in _x12] == [([], [], ["other_form"]), ([], [], ["other_variety"]), ([], [], ["other_variety"])],
   "A3 · A4: 직원 화면 응답 — 메인 키워드가 부서지지 않아 다른 형태 · 다른 대상으로 빠진다: %s" % _x12)
# A4(독립 확인 2차 · 후속 2) — 「뜻」이 아닌 말 자리는 받은 열쇠에서 정한다. 시즌어 · 꾸밈말을 떼고 새로 붙은 '따뜻' · '뜻깊' 은 보호하지 않는다(두 방향 모두 고치기 전과 같다).
_y12 = [_api9(_b9(m, n, [k])) for m, n, k in (("겨울극세사이불", "합성 겨울 극세사이불 따뜻한", "따 성탄 뜻한 극세사이불"),
                                               ("겨울극세사이불", "합성 겨울 극세사이불 따뜻한", "따 수제 뜻한 극세사이불"),
                                               ("기념감사카드", "합성 기념 감사카드 깊은", "뜻 졸업 깊은 감사카드"),
                                               ("겨울극세사이불", "합성 겨울 극세사이불 따뜻한", "따뜻한 극세사이불"))]
_yi12 = [len(_f10([k], main=m, name=n)["keywords"]["groups"]["info"]) for m, n, k in (("겨울극세사이불", "합성 겨울 극세사이불 따뜻한", "따 성탄 뜻한 극세사이불"),
                                                                                     ("기념감사카드", "합성 기념 감사카드 깊은", "뜻 졸업 깊은 감사카드"))]
ok([[r_ for _, r_ in e_] for _, _, e_ in _y12] == [["other_variety"], ["other_variety"], ["info_intent"], []]
   and [t_ for _, t_, _ in _y12] == [[], [], [], ["따뜻한 극세사이불"]] and _yi12 == [0, 1],
   "A4(2차): 직원 화면 응답 · 제안서 재료 — 떼고 새로 붙은 '따뜻' 은 다른 종류(알아보는 말 0) · 새로 붙은 '뜻깊' 은 정보 탐색어(알아보는 말 1) · 받은 열쇠의 '따뜻한' 은 보호: %s / %s"
   % (_y12, _yi12))
# K3 · K4(2026-12-15 · 후속 2 · 대표 「추천대로」) — 판정기 시험 test_keyword_fit 의 K3 · K4 와 한 벌.
#   메인 키워드 안에 통째로 든 표지('유모차이불' 의 '차이' · '다이어트도시락' 의 '다이어트')와 「뜻」이 아닌 말 속의 '뜻'('따뜻한')은 정보 탐색어 표지가 아니다.
_FIX12 = [("유모차이불", "아기 유모차 이불", "유모차이불 세트"), ("다이어트도시락", "닭가슴살 다이어트 도시락", "저염 다이어트도시락"),
          ("극세사이불", "따뜻한 극세사 이불", "따뜻한 극세사이불"), ("추천도서", "베스트셀러 추천도서 세트", "추천도서 세트")]
ok(not any(pf.is_info_keyword(fn(k), m) for m, _, k in _FIX12 for fn in (str, _nosp10, _spread10, _wide9))
   and all(pf.is_info_keyword(k) for _, _, k in _FIX12[:2] + _FIX12[3:]) and not pf.is_info_keyword("따뜻한 이불"),
   "K3 · K4: 제안서 재료 — 메인 키워드 안에 통째로 든 표지 · '따뜻한' 의 '뜻' 은 정보 갈래로 보내지 않는다(메인 키워드를 주지 않으면 앞 셋은 종전 그대로): %s"
   % [(m, k) for m, _, k in _FIX12 if pf.is_info_keyword(k, m)])
ok(all(_one11(m, n, fn(k)) == (True, True, []) for m, n, k in _FIX12 for fn in (str, _nosp10, _spread10, _wide9, _wan10)),
   "K3 · K4: 직원 화면 응답 — 이 후보들은 통과하고 공략 키워드가 된다(띄어 적든 붙여 적든 · 폭이 달라도): %s"
   % [(k, fn.__name__, _one11(m, n, fn(k))) for m, n, k in _FIX12 for fn in (str, _nosp10, _spread10, _wide9, _wan10) if _one11(m, n, fn(k)) != (True, True, [])][:3])
_fd12 = _f10(["저염 다이어트도시락", "다이어트도시락 만들기", "다이어트도시락 라면", "다이어트 도시락 레시피"], main="다이어트도시락", name="닭가슴살 다이어트 도시락 7팩")["keywords"]
ok([t["keyword"] for t in _fd12["targets"]] == ["저염 다이어트도시락"] and sorted(x["keyword"] for x in _fd12["groups"]["info"]) == ["다이어트 도시락 레시피", "다이어트도시락 만들기"]
   and ("다이어트도시락 라면", "other_form") in [(x["keyword"], x["reason"]) for x in _fd12["excluded"]],
   "K3: 제안서 재료 — 메인 키워드 밖의 진짜 정보어는 그대로 정보 갈래 · 면 이름이 붙은 것은 다른 형태로 빠진다: %s / %s / %s"
   % ([t["keyword"] for t in _fd12["targets"]], [x["keyword"] for x in _fd12["groups"]["info"]], [(x["keyword"], x["reason"]) for x in _fd12["excluded"]]))
_fa11 = _api9(_b9("교구", "원목 교구", ["나비 교구", "교구 비교", "나비교구 추천", "원목 교구 세트"]))
ok(_fa11[1] == ["나비 교구", "원목 교구 세트"] and _fa11[2] == [], "K1-a: 직원 화면 응답 — 진짜 정보어는 공략 키워드에 없다: %s" % (_fa11,))

# K2(2026-12-15 · 후속) — 10차 결과 ③: 짧은 영문 탈락어('ab' · 'ml')가 다른 영문 낱말('TABLET' · 'HTML') 안에서 걸려 그 칸이 규칙 문장으로 돌아갔다.
#   영문 낱말은 통째로 견준다(keyword_fit.key_in_text) — 열쇠의 가장자리가 영문자면 공백 없이 붙은 영문자 옆에서는 걸리지 않는다.
_f11 = _f10(["합성냄비 세트", "AB", "ＭＬ", "당근마켓 합성냄비"])


def _sent11(f_, text):
    good_, bad_ = pc.validate({"data.gap1": text}, f_)
    return "채택" if "data.gap1" in good_ else str(dict(bad_).get("data.gap1"))


ok(_f11["keywords"]["banned"] == ["ab", "ml", "당근마켓합성냄비"] and pc._banned_keywords(_f11) == ["ab", "ml", "당근마켓합성냄비"],
   "K2: 시험 재료 — 짧은 영문 관련어 'AB' · 'ML' 이 탈락해 금지어 열쇠 'ab' · 'ml' 이 됐다: %s" % _f11["keywords"]["banned"])
_OK11 = ["TABLET 거치대와 함께 쓰는 합성냄비입니다.", "ＴＡＢＬＥＴ 거치대와 함께 쓰는 합성냄비입니다.", "HTML 상세페이지에 합성냄비 사진을 보완하세요.",
         "html 상세페이지를 보완하세요.", "합성냄비 세트를 광고 키워드로 활용하세요."]
_NG11 = [("AB 등급 합성냄비입니다.", "ab"), ("합성냄비 AB형을 권합니다.", "ab"), ("합성냄비(ＡＢ) 구성을 살펴보세요.", "ab"), ("A B 구성의 합성냄비입니다.", "ab"),
         ("TABLET 과 AB 를 함께 적었습니다.", "ab"), ("ML 단위로 적어 주세요.", "ml"), ("용량은 ㎖ 로 적어 주세요.", "ml"), ("AI ML 방식의 합성냄비입니다.", "ml"),
         ("당근마켓 합성냄비를 활용하세요.", "당근마켓합성냄비")]
ok([_sent11(_f11, t) for t in _OK11] == ["채택"] * len(_OK11) and [_sent11(_f11, t) for t, _ in _NG11] == ["탈락 키워드 " + k for _, k in _NG11],
   "K2: 다른 영문 낱말 안의 글자는 탈락 키워드가 아니다('TABLET' · 'HTML') — 낱말로 적힌 것은 종전대로 걸린다: %s / %s"
   % ([(t, _sent11(_f11, t)) for t in _OK11 if _sent11(_f11, t) != "채택"], [(t, _sent11(_f11, t)) for t, k in _NG11 if _sent11(_f11, t) != "탈락 키워드 " + k]))
_fu11 = _f10(["합성냄비 세트", "AB", "ML"], rank="unknown")
ok(_copy_mode("filter", lambda: [_sent11(_fu11, "TABLET 거치대와 함께 쓰는 합성냄비입니다."), _sent11(_fu11, "AB 등급 합성냄비입니다.")]) == ["채택", "탈락 키워드 ab"],
   "K2: 순위를 못 잰 제안서를 「거르기」로 켰을 때도 같다")


# 구조(10차) — 공백을 둔 꼴(text_key)이나 공백만 뗀 꼴(nospace)로 키워드를 보는 자리가 다시 생기면 이 시험이 묻는다.
def _where10(lines, token):
    out, cur = [], "(모듈)"
    for ln in lines:
        m_ = re.match(r"(?:def|class)\s+(\w+)", ln)
        if m_:
            cur = m_.group(1)
        elif ln and not ln[0].isspace() and not ln.startswith(("#", ")", "]", "}")):
            cur = "(모듈)"
        if token in ln and not ln.lstrip().startswith("#") and not ln.startswith("def " + token):
            out.append(cur)
    return sorted(set(out))


_srcc10 = open(os.path.join(os.path.dirname(os.path.abspath(pc.__file__)), "proposal_copy.py"), encoding="utf-8").read().splitlines()
ok(_where10(_src9, "text_key(") == ["name_keyword_head"] and "_INFO_MARKERS_KEY = tuple(dict.fromkeys(keyword_fit.kw_key(m)" in "\n".join(_src9),
   "L3(10차 · 구조): proposal_facts 에서 공백을 둔 꼴(text_key)은 상품명 앞 30자를 셀 때만 쓴다 · 정보 탐색어 표지는 열쇠로 만든다: %s" % _where10(_src9, "text_key("))
ok("_banned_keywords" not in _where10(_srcc10, "nospace(") and _where10(_srcc10, "kw_key(") == ["_banned_keywords"]
   and _where10(_srcc10, "key_text(") == _where10(_srcc10, "key_in_text(") == ["validate"],
   "L3(10차 · 구조 · K2): 문장 검사의 금지어 목록은 공백만 뗀 꼴(nospace)로 만들지 않는다 — 목록은 열쇠(kw_key)로 담고, 문장은 열쇠 글자열(key_text)로 바꿔 "
   "낱말로 찾는다(key_in_text): %s / %s / %s" % (_where10(_srcc10, "nospace("), _where10(_srcc10, "kw_key("), _where10(_srcc10, "key_in_text(")))
_srck11 = open(os.path.join(os.path.dirname(os.path.abspath(pc.__file__)), "keyword_fit.py"), encoding="utf-8").read().splitlines()
_srcm11 = open(os.path.join(os.path.dirname(os.path.abspath(pc.__file__)), "main.py"), encoding="utf-8").read()
ok(_where10(_src9, "is_info_keyword(") == ["group_keywords", "pick_targets"] and "is_info_keyword(r[\"keyword\"])" not in "\n".join(_src9)
   and "name_worthy(r[\"keyword\"])" not in "\n".join(_src9) and "is_info_intent(kw)" not in "\n".join(_srck11)
   and "_kf.name_worthy(r[\"keyword\"], b.get(\"keyword\") or \"\")" in _srcm11,
   "K1(구조): 정보 탐색어를 묻는 자리(판정기 · 재료 · 직원 화면 응답의 「상품명에 넣을 후보」)는 모두 메인 키워드를 함께 준다 — 한 자리라도 빼면 같은 후보가 자리에 따라 갈린다: %s"
   % _where10(_src9, "is_info_keyword("))

# ── 2026-12-16 쉬운 말 · 독립 확인 1차 C — 공략 키워드가 없을 때의 규칙 문장(targets.killer)이 순위 얘기로 잡혀 칸이 잠겼다
#    (「검색만 많은」 — 「검색」 뒤에 「량 · 어 · 광고 …」가 아니면 순위 얘기로 본다). 바꾸기 전처럼 잠기지 않고, 걸러 쓰기에서 AI 문장을 받는다.
import copy as _copy16
_f16 = _copy16.deepcopy(f)
_f16["version"] = 3
_f16["rank"] = {"status": "미확인", "rank": None, "page": None, "searched": None, "reason": "no_market_data"}
_f16.setdefault("keywords", {})["targets"] = []
_c16 = pc.template(_f16)
ok(pc.is_rank_unknown(_f16) and "targets.killer" not in pc.rank_locked(_c16) and "검색량을 확인한 것이 없었습니다" in _c16["targets.killer"],
   "쉬운 말(12/16): 순위 미확인 · 공략 키워드 0개 — 공략 키워드 칸 규칙 문장은 순위 얘기가 아니다(잠기지 않음): %s" % _c16["targets.killer"][:60])
ok(not [k for k, v in _c16.items() if isinstance(v, str) and k not in pc.rank_locked(_c16) and pc.rank_state_said(pc.keyword_fit.nospace(v), quote=k.startswith("voc.hook"))],
   "쉬운 말(12/16): 공략 키워드 0개일 때도 열린 칸의 규칙 문장은 스스로 검사를 통과한다")
_g16 = pc.generate(_f16, client=_FakeClient(_json.dumps({"targets.killer": "상품의 특징을 알기 쉽게 설명합니다."}, ensure_ascii=False)))
ok("targets.killer" in _g16["source"]["ai"] and _g16["copy"]["targets.killer"] == "상품의 특징을 알기 쉽게 설명합니다.",
   "쉬운 말(12/16): 걸러 쓰기(filter)에서 공략 키워드 칸 AI 문장을 받는다: %s" % _g16["source"]["ai"])
_said16 = [t for t in ("그 가운데 이 상품을 찾는 말만 골라 상품명과 광고에 넣어, 찾는 손님을 데려옵니다.",
                        "카테고리 인기 검색어는 시장 전체의 흐름이라 상품명에 그대로 넣지 않습니다.") if pc.rank_state_said(pc.keyword_fit.nospace(t))]
ok(_said16 == [], "쉬운 말(12/16): 시장 장표 새 규칙 문장은 순위 얘기로 잡히지 않는다: %s" % _said16)


# ⑰ 2026-12-17 대표 「고치자」 — 제안서 규칙 문장의 어려운 말(「공략 → 연관 → 대형」 · 「분석 키워드」 · 「1페이지 점령」 · 「퍼널」 · 「전환 임계점」).
#   ① 규칙 문장에 그 말이 없다 ② 순위 미확인 때 잠기는 칸(rank_locked)이 바뀌기 전과 같다 ③ AI 문장에 있으면 그 칸은 규칙 문장을 쓴다.
import importlib.util as _ilu  # noqa: E402
_old17_path = os.environ.get("PROPOSAL_COPY_BEFORE_PLAIN")
_cases17 = {"표본": f, "순위 미노출(경쟁 상품 받음)": fm, "순위 미확인 · 공략 키워드 없음": _f16,
            "순위 미확인 · 상품명 모름": _facts8("unknown", False), "순위 7위": pf.build(with_market(7))}
for _n17, _x17 in _cases17.items():
    _c17 = pc.template(_x17)
    _hit17 = sorted({k for k, v in _c17.items() if isinstance(v, str) and any(w in v for w in pc._PLAIN_BANNED)})
    ok(_hit17 == [], "쉬운 말(12/17) [%s]: 규칙 문장에 어려운 말 없음: %s" % (_n17, _hit17))
_e17 = pc.template(f)["expand.killer"]
ok("공략 키워드에서 연관 키워드로" in _e17 and "이번에 살펴본 키워드" in _e17 and "→" not in _e17, "쉬운 말(12/17): 키워드 확장 강조 글: %s" % _e17[:80])
if _old17_path:
    # 바꾸기 전 판(배포된 main)의 규칙 문장으로 잠기는 칸을 견준다 — 경로를 받았을 때만(PR 검사에서는 건너뜀).
    _sp17 = _ilu.spec_from_file_location("proposal_copy_before_plain", _old17_path)
    _old17 = _ilu.module_from_spec(_sp17)
    _sp17.loader.exec_module(_old17)
    for _n17, _x17 in _cases17.items():
        _was, _now = pc.rank_locked(_old17.template(_x17)), pc.rank_locked(pc.template(_x17))
        ok(_was == _now, "쉬운 말(12/17) [%s]: 순위 미확인 때 잠기는 칸이 전과 같다 (전 %s · 지금 %s)" % (_n17, sorted(_was), sorted(_now)))
# 순위를 잰 분석이어야 AI 문장을 받는다(순위 미확인은 기본이 규칙 문장만) — 받은 칸이 있는지도 함께 본다.
_g17 = pc.generate(_cases17["순위 7위"], client=_FakeClient(_json.dumps({"expand.killer": "공략 → 연관 → 대형 순서로 넓힙니다.",
                   "targets.killer": "경쟁이 덜한 키워드부터 1페이지를 점령합니다.", "persona.killer": "주로 주말 저녁에 휴대폰으로 찾는 손님입니다."}, ensure_ascii=False)))
ok("persona.killer" in _g17["source"]["ai"] and "expand.killer" not in _g17["source"]["ai"] and "targets.killer" not in _g17["source"]["ai"]
   and "→" not in _g17["copy"]["expand.killer"] and "점령" not in _g17["copy"]["targets.killer"],
   "쉬운 말(12/17): 화살표 · 「점령」이 든 AI 문장은 버리고 규칙 문장(다른 칸 AI 문장은 받음): %s · %s" % (_g17["source"]["ai"], _g17.get("aiProblems")))
ok("14) 광고주가 바로 읽는 쉬운 말로 쓴다" in pc.prompt(f, pc.template(f)), "쉬운 말(12/17): AI 요청문에 쉬운 말 규칙(14)")
# 이탈 단계 강조 글 — 순위를 잰 분석의 첫 문장은 「먼저 보완할 곳」(점수로 고른 단계라 「가장 많이 빠져나간다」고 말하지 않는다).
_fk17 = pc.template(_cases17["순위 7위"])["funnel.killer"]
ok("상품을 찾고 다시 사기까지의 과정에서 먼저 보완할 곳은 「" in _fk17 and "빠져나가" not in _fk17,
   "쉬운 말(12/17): 이탈 단계 강조 글 첫 문장: %s" % _fk17[:70])
# 문장 판본 — enrich 는 성공 · 실패 두 길 모두 copyMeta.wording = 3 을 남긴다(전산 화면이 이 값으로 장표 글자를 고른다).
_e17ok = pv.enrich(bundle(), api_key="")
_gen17 = pc.generate
try:
    def _fail17(*a, **k):
        raise RuntimeError("시험용 실패")
    pc.generate = _fail17
    _e17ng = pv.enrich(bundle(), api_key="")
finally:
    pc.generate = _gen17
ok(pv.COPY_WORDING == 3 and _e17ok["copyMeta"].get("wording") == 3 and _e17ng["copyMeta"].get("wording") == 3
   and _e17ng["copyMeta"]["aiProblems"] == ["generate-failed"],
   "쉬운 말(12/17): 문장 판본 3 — 성공 %r · 실패 %r" % (_e17ok["copyMeta"].get("wording"), _e17ng["copyMeta"]))

print(f"proposal_v3: {passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
