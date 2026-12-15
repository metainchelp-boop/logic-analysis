"""분류 인기 키워드: 데이터랩이 답하지 않은 것(한도 소진 · 오류)을 지수 0 으로 지어내지 않는다. 네트워크 미사용.

2026-12-14 독립 확인 2차 L4 — 보관함이 비어 있고 하루 한도가 바닥난 상태에서 데이터랩을 한 번도 못 불렀는데도
연관 키워드가 그대로 「분류 인기 키워드」로 나가고, 그 값이 24시간 보관되고, 제안서에 「올바른 분류로 다시 받았다」는
표시가 붙었다. 「못 받은 것」과 「지수 0」을 가른다.
"""
import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import datalab  # noqa: E402
import proposal_v3  # noqa: E402
from proposal_fixture import bundle  # noqa: E402

RELATED = [{"keyword": "예시말%d" % i, "totalVolume": 1000 - i * 10} for i in range(10)]
FIRST = [r["keyword"] for r in RELATED[:5]]
SECOND = [r["keyword"] for r in RELATED[5:]]


def rows_for(body, skip=(), empty=()):
    """요청한 키워드마다 두 달치 줄을 돌려준다. skip = 줄 자체가 없는 말 · empty = 줄은 있는데 값이 빈 말."""
    out = []
    for n, group in enumerate(body["keyword"]):
        name = group["name"]
        if name in skip:
            continue
        pts = [] if name in empty else [{"period": "2026-10-01", "ratio": 10 + n}, {"period": "2026-11-01", "ratio": 20 + n * 3}]
        out.append({"title": name, "keyword": group["param"], "data": pts})
    return {"results": out}


def only_keyword_lists(answer):
    """인기 키워드 묶음(키워드 2개 이상)에만 답하는 가짜 데이터랩 — 성별·연령·추이 호출에는 빈 값."""
    def post(endpoint, body):
        if endpoint == "category/keywords" and len(body.get("keyword") or []) >= 2:
            return answer(body)
        return {}
    return post


class CategoryPopularKeywordsTests(unittest.TestCase):
    def test_no_answer_makes_no_list(self):
        with patch.object(datalab, "_datalab_post", return_value={}) as up:
            self.assertEqual(datalab.get_category_popular_keywords("메인말", "50000006", RELATED), {})
            self.assertEqual(up.call_count, 2)
        with patch.object(datalab, "_datalab_post", return_value={"results": []}) as up:
            self.assertEqual(datalab.get_category_popular_keywords("메인말", "50000006", RELATED,
                                                                   sub_cid="50000145", sub_name="예시분류"), {})
            self.assertEqual(up.call_count, 4)   # 소분류 2 + 대분류 2 — 어느 쪽도 답이 없었다

    def test_answered_list_is_unchanged(self):
        with patch.object(datalab, "_datalab_post", side_effect=lambda ep, body: rows_for(body)):
            got = datalab.get_category_popular_keywords("메인말", "50000006", RELATED)
        self.assertEqual(len(got["popular"]), 10)
        self.assertEqual({p["keyword"] for p in got["popular"]}, set(FIRST + SECOND))
        self.assertTrue(all(p["currentIndex"] > 0 for p in got["popular"]))
        self.assertEqual(got["popular"], sorted(got["popular"], key=lambda p: -p["currentIndex"]))
        self.assertTrue(got["rising"] and all(r["growth"] > 20 for r in got["rising"]))

    def test_unanswered_batch_is_left_out(self):
        answers = iter([None, {}])   # 첫 묶음은 답 · 둘째 묶음은 실패

        def post(endpoint, body):
            return rows_for(body) if next(answers) is None else {}
        with patch.object(datalab, "_datalab_post", side_effect=post):
            got = datalab.get_category_popular_keywords("메인말", "50000006", RELATED)
        self.assertEqual({p["keyword"] for p in got["popular"]}, set(FIRST))
        self.assertFalse({p["keyword"] for p in got["popular"]} & set(SECOND))

    def test_missing_row_is_dropped_but_answered_zero_stays(self):
        post = lambda ep, body: rows_for(body, skip={FIRST[1]}, empty={FIRST[0]})  # noqa: E731
        with patch.object(datalab, "_datalab_post", side_effect=post):
            got = datalab.get_category_popular_keywords("메인말", "50000006", RELATED)
        by = {p["keyword"]: p for p in got["popular"]}
        self.assertNotIn(FIRST[1], by)                      # 줄이 안 왔다 — 못 받은 것
        self.assertEqual(by[FIRST[0]]["currentIndex"], 0)   # 줄은 왔고 값이 비었다 — 데이터랩이 답한 0
        self.assertEqual(len(by), 9)

    def test_rows_for_other_titles_are_not_an_answer(self):
        """독립 확인 3차 L4 — 물은 키워드의 줄은 하나도 없고 다른 제목의 줄만 온 응답은 「못 받은 것」이다."""
        stray = {"results": [{"title": "묻지않은말", "keyword": ["묻지않은말"],
                              "data": [{"period": "2026-10-01", "ratio": 50}, {"period": "2026-11-01", "ratio": 80}]}]}
        with patch.object(datalab, "_datalab_post", return_value=stray):
            self.assertEqual(datalab.get_category_popular_keywords("메인말", "50000006", RELATED), {})
            self.assertEqual(datalab.get_category_popular_keywords("메인말", "50000006", RELATED,
                                                                   sub_cid="50000145", sub_name="예시분류"), {})
        answers = iter([None, stray])   # 첫 묶음은 제대로 · 둘째 묶음은 엉뚱한 줄만

        def post(endpoint, body):
            return rows_for(body) if next(answers) is None else stray
        with patch.object(datalab, "_datalab_post", side_effect=post):
            got = datalab.get_category_popular_keywords("메인말", "50000006", RELATED)
        self.assertEqual({p["keyword"] for p in got["popular"]}, set(FIRST))

    def test_subcategory_falls_back_then_gives_up_without_answer(self):
        calls = []

        def post(endpoint, body):
            calls.append(body["category"])
            return rows_for(body, empty=set(FIRST + SECOND)) if body["category"] == "50000145" else {}
        with patch.object(datalab, "_datalab_post", side_effect=post):
            got = datalab.get_category_popular_keywords("메인말", "50000006", RELATED, sub_cid="50000145", sub_name="예시분류")
        self.assertEqual(calls, ["50000145", "50000145", "50000006", "50000006"])
        self.assertEqual(got, {})   # 소분류는 전부 지수 0 → 대분류로 넘어갔는데 대분류는 답이 없다


class QuotaExhaustedTests(unittest.TestCase):
    """보관함이 비어 있고 하루 한도가 바닥났을 때 — 데이터랩을 부르지 않고, 목록도 보관도 표시도 만들지 않는다."""

    def setUp(self):
        self.store = {}
        self.enterContext(patch.multiple(datalab, NAVER_CLIENT_ID="synthetic", NAVER_CLIENT_SECRET="synthetic"))
        self.enterContext(patch.object(datalab, "_cache_get", side_effect=self.store.get))
        self.enterContext(patch.object(datalab, "_cache_set", side_effect=lambda k, v, *a, **kw: self.store.__setitem__(k, v)))
        self.enterContext(patch.object(datalab, "_resolve_subcategory_cid", return_value=(None, "")))
        self.enterContext(patch.object(datalab.time, "sleep"))
        self.http = self.enterContext(patch.object(datalab.requests, "post", new=MagicMock()))

    def fetchers(self):
        return {"datalab": lambda kw, c1, c2, c3, rel, skip=(): datalab.analyze_datalab(kw, c1, rel, c2, c3, skip=skip),
                "category_known": datalab.category_known}

    def payload(self):
        b = bundle()
        b["datalab"] = {"categoryDefaulted": True, "trend": b["datalab"].get("trend"),
                        "categoryKeywords": b["datalab"].get("categoryKeywords")}
        return b

    def test_analyze_without_quota_returns_no_keywords_and_caches_nothing(self):
        with patch.object(datalab, "datalab_quota_exhausted", return_value=True):
            got = datalab.analyze_datalab("메인말", "식품", RELATED, "축산물", "")
        self.assertEqual(self.http.call_count, 0)
        self.assertNotIn("categoryKeywords", got)
        self.assertEqual(sorted(got), ["quotaNotice"])
        self.assertEqual(self.store, {})

    def test_proposal_refill_without_quota_stays_unknown(self):
        with patch.object(datalab, "datalab_quota_exhausted", return_value=True):
            out = proposal_v3.enrich(self.payload(), api_key="", fetch=self.fetchers())
        self.assertEqual(self.http.call_count, 0)
        self.assertNotIn("categoryRefilled", out["datalab"])
        self.assertTrue(out["datalab"].get("categoryDefaulted"))
        self.assertEqual(out["facts"]["datalab"]["categoryPopular"], [])
        self.assertEqual(out["facts"]["datalab"]["rising"], [])
        self.assertFalse([k for k in self.store if "#catkw" in k])

    def test_value_kept_by_the_old_version_is_not_read(self):
        """독립 확인 3차 L4 — 종전 판이 못 받고도 지수 0 으로 채워 보관한 값('…#catkw')은 새 판이 읽지 않는다."""
        self.assertNotEqual(datalab.CATKW_CACHE_SUFFIX, "#catkw")
        poison = {"popular": [{"keyword": r["keyword"], "volume": r["totalVolume"], "growth": 0, "currentIndex": 0} for r in RELATED],
                  "rising": []}
        asked = []

        def old_store(key):
            asked.append(key)
            return poison if key.endswith("#catkw") else self.store.get(key)
        with patch.object(datalab, "_cache_get", side_effect=old_store), \
                patch.object(datalab, "datalab_quota_exhausted", return_value=True):
            got = datalab.analyze_datalab("메인말", "식품", RELATED, "축산물", "")
            out = proposal_v3.enrich(self.payload(), api_key="", fetch=self.fetchers())
        self.assertEqual(self.http.call_count, 0)
        self.assertNotIn("categoryKeywords", got)
        self.assertNotIn("categoryRefilled", out["datalab"])
        self.assertEqual(out["facts"]["datalab"]["categoryPopular"], [])
        self.assertFalse([k for k in asked if k.endswith("#catkw")])          # 옛 이름은 묻지도 않는다
        self.assertTrue([k for k in asked if k.endswith(datalab.CATKW_CACHE_SUFFIX)])

    def test_proposal_refill_with_answer_is_marked_and_cached(self):
        post = only_keyword_lists(rows_for)
        with patch.object(datalab, "datalab_quota_exhausted", return_value=False), \
                patch.object(datalab, "_datalab_post", side_effect=post):
            out = proposal_v3.enrich(self.payload(), api_key="", fetch=self.fetchers())
        self.assertEqual(out["datalab"].get("categoryRefilled"), "식품")
        self.assertNotIn("categoryDefaulted", out["datalab"])
        self.assertTrue(out["facts"]["datalab"]["categoryPopular"])
        self.assertEqual(len([k for k in self.store if k.endswith(datalab.CATKW_CACHE_SUFFIX)]), 1)
        self.assertFalse([k for k in self.store if k.endswith("#catkw")])   # 옛 이름으로는 적지 않는다


if __name__ == "__main__":
    unittest.main()
