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
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.abspath(os.path.join(HERE, "..")))
sys.path.insert(0, HERE)

import proposal_copy as pc  # noqa: E402
import proposal_facts as pf  # noqa: E402
import proposal_v3 as pv  # noqa: E402
from proposal_fixture import bundle  # noqa: E402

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
ok(bad == [], "규칙 문장은 스스로 검사를 통과한다: %s" % bad)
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
    "summary.now": "평점 4.8점과 리뷰 50건을 갖췄습니다.",
    "summary.problem": "월 매출 300만원이 기대됩니다.",
    "summary.solution": "반드시 1위를 만듭니다.",
    "diag.situation": "판매량이 1234건입니다.",
    "없는칸": "x",
    "summary.conclusion": "가" * 999,
}, f)
reasons = dict(v_bad)
ok("summary.now" in v_ok, "사실 숫자만 쓴 칸은 통과")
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
    "summary.now": "리뷰 50건, 평점 4.8점의 신뢰를 이미 갖추셨습니다.",
    "summary.problem": "광고비 500만원이면 됩니다.",
}, ensure_ascii=False) + "\n```")
r = pc.generate(f, client=fake)
ok(fake.calls == 1, "AI 1회 호출")
ok(r["copy"]["summary.now"].startswith("리뷰 50건, 평점"), "통과한 칸만 AI 문장")
ok(r["copy"]["summary.problem"] == c["summary.problem"], "버린 칸은 규칙 문장")
ok(r["source"]["ai"] == ["summary.now"], "출처 기록")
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
v_ok2, v_bad2 = pc.validate({"summary.now": "현재 쇼핑 검색에서 미노출 상태입니다.",
                             "diag.bottleneck": "상위 노출이 확인되지 않아 노출이 부족합니다.",
                             "summary.problem": "순위는 이번 분석에서 확인하지 못했습니다."}, f)
ok(dict(v_bad2).get("summary.now") == "순위 단정" and dict(v_bad2).get("diag.bottleneck") == "순위 단정" and "summary.problem" in v_ok2,
   "순위 미확인 — AI 가 노출이 없다고 쓰면 그 칸을 버린다")
ok(pc.validate({"summary.now": "현재 쇼핑 검색에서 미노출 상태입니다."}, fm)[1] == [], "순위를 쟀으면 미노출이라고 써도 된다")
v_ok3, v_bad3 = pc.validate({"summary.now": "순위 미확인은 미노출을 뜻하지 않습니다.",
                             "summary.problem": "이 상품은 검색 결과에 나오지 않습니다.",
                             "diag.situation": "노출은 확보했습니다.",
                             "diag.bottleneck": "이미 1페이지에 올라와 있습니다.",
                             "diag.opportunity": "상위 노출을 확보하는 것이 먼저이며, 순위는 상담 때 함께 확인해 우선순위를 정합니다."}, f)
ok("summary.now" in v_ok3 and "diag.opportunity" in v_ok3, "순위 미확인 — 「미노출을 뜻하지 않는다」 · 계획을 말하는 문장은 살린다: %s" % v_bad3)
ok(all(dict(v_bad3).get(k) == "순위 단정" for k in ("summary.problem", "diag.situation", "diag.bottleneck")),
   "순위 미확인 — 「검색 결과에 나오지 않는다」(없다) · 「노출은 확보했다」「1페이지에 올라와 있다」(있다)는 버린다: %s" % v_bad3)
ok(pc.validate({"summary.problem": "이 상품은 검색 결과에 나오지 않습니다.", "diag.situation": "노출은 확보했습니다."}, fm)[1] == [],
   "순위를 쟀으면 그 문장들은 종전처럼 통과한다")
ok(pc.validate(c, f)[1] == [], "순위 미확인 규칙 문장은 스스로의 검사를 통과한다: %s" % pc.validate(c, f)[1])
ok("facts.rank.status" in pc.prompt(f, c) and "facts.product.name" in pc.prompt(f, c), "프롬프트에 순위·상품명 미확인 규칙")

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

# 상세 HTML 에서 읽기(표준 라이브러리 · 2026-12-14 운영 보관분 300건의 모양)
ok(de.store_fans('<span class="a" style="b: c;">관심고객수 12,345</span><div class="N"><button>') == 12345, "관심고객수 — 같은 span 안")
ok(de.store_fans("<span>관심고객수</span> <em>7</em>") == 7 and de.store_fans("<p>알림받기</p>") is None, "관심고객수 — 태그 사이 · 없으면 None")
ok(de.store_fans("관심고객수 99,999,999,999") is None, "관심고객수 — 상식 밖 숫자는 버린다")
ok(de.store_fans("관심고객수 1.2만") is None and de.store_fans("관심고객수 3천") is None and de.store_fans("관심고객수 999+") is None,
   "관심고객수 — 어림값(1.2만 · 3천 · 999+)은 일부만 읽지 않고 미확인")
ok(de.store_fans("관심고객수 1,2,3") is None and de.store_fans("관심고객수 12,34") is None and de.store_fans("관심고객수 12.5") is None,
   "관심고객수 — 모르는 숫자 표기는 미확인")
ok(de.store_fans("관심고객수 0</span>") == 0 and de.store_fans("관심고객수 12345명") == 12345 and de.store_fans("관심고객수 1,234,567.") == 1234567,
   "관심고객수 — 0 · 쉼표 없는 수 · 「명」 · 문장 끝 마침표는 읽는다")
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
ok(pc.validate(cs, fs)[1] == [], "SEO: 그 문장도 검사를 통과한다")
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
ok(pf.build(old_seo)["seo"]["suggestions"] == ["상품명이 너무 짧습니다. 핵심 키워드와 속성을 추가하세요."], "SEO: 진단 상세가 없는 옛 자료는 문장을 그대로 둔다")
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

print(f"proposal_v3: {passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
