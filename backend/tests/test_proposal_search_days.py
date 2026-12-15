"""맞춤제안서 요일별 검색 지수: 통합검색 일별 28일(어제까지 꼭 4주 · 어제 값만 없으면 그제까지). 빠진 날·다른 기간·다른 검색어 구분. 네트워크 미사용."""
import sys
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import datalab


def frozen(utc: datetime):
    class FrozenClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return utc.astimezone(tz)
    return FrozenClock


# 서울에서는 2026-12-14 01:00 → 어제 = 12-13(일), 시작 = 11-16(월).
NOW = datetime(2026, 12, 13, 16, tzinfo=timezone.utc)
DAYS = [(date(2026, 11, 16) + timedelta(days=i)).isoformat() for i in range(28)]


class ProposalSearchDaysTests(unittest.TestCase):
    def setUp(self):
        self.keyword = "절연 장갑"
        self.points = [{"period": d, "ratio": 100 if i == 27 else 40 + i} for i, d in enumerate(DAYS)]
        self.group = {"title": self.keyword, "keywords": [self.keyword], "data": self.points}
        self.response = {"startDate": DAYS[0], "endDate": DAYS[-1], "timeUnit": "date", "results": [self.group]}
        self.store = {}
        self.enterContext(patch.multiple(datalab, DATALAB_SEARCH_CLIENT_ID="synthetic",
                                         DATALAB_SEARCH_CLIENT_SECRET="synthetic", datetime=frozen(NOW)))
        self.enterContext(patch.object(datalab, "_cache_get", side_effect=self.store.get))
        self.enterContext(patch.object(datalab, "_cache_set", side_effect=self.store.__setitem__))
        self.upstream = self.enterContext(patch.object(datalab, "_datalab_search_post",
                                                       return_value=self.response))

    def test_twenty_eight_days_one_query_and_cache(self):
        out = datalab.get_proposal_search_days(f"  {self.keyword} ")
        self.assertEqual((out["startDate"], out["endDate"], out["timeUnit"]), (DAYS[0], DAYS[-1], "date"))
        self.assertEqual([p["date"] for p in out["days"]], DAYS)
        self.assertEqual(out["days"][-1], {"date": DAYS[-1], "ratio": 100})
        body = self.upstream.call_args.args[0]
        self.assertEqual((body["startDate"], body["endDate"], body["timeUnit"]), (DAYS[0], DAYS[-1], "date"))
        self.assertEqual(body["keywordGroups"], [{"groupName": self.keyword, "keywords": [self.keyword]}])
        self.assertIs(datalab.get_proposal_search_days(self.keyword), out)
        self.assertEqual(self.upstream.call_count, 1)

    def test_missing_day_other_period_other_keyword_are_none(self):
        self.group["data"] = self.points[:-1]
        self.assertIsNone(datalab.get_proposal_search_days(self.keyword))
        self.group["data"] = self.points
        self.response["endDate"] = "2026-12-12"
        self.assertIsNone(datalab.get_proposal_search_days(self.keyword))
        self.response["endDate"] = DAYS[-1]
        self.group["title"] = "다른 말"
        self.assertIsNone(datalab.get_proposal_search_days(self.keyword))
        self.assertEqual(self.store, {})

    def test_bad_ratio_all_zero_and_no_key_are_none(self):
        self.points[3]["ratio"] = "12"
        self.assertIsNone(datalab.get_proposal_search_days(self.keyword))
        for p in self.points:
            p["ratio"] = 0
        self.assertIsNone(datalab.get_proposal_search_days(self.keyword))
        with patch.multiple(datalab, DATALAB_SEARCH_CLIENT_ID="", DATALAB_SEARCH_CLIENT_SECRET=""):
            self.assertIsNone(datalab.get_proposal_search_days(self.keyword))
        self.assertIsNone(datalab.get_proposal_search_days("   "))
        self.assertEqual(self.store, {})


    # ── 어제 값이 아직 없는 새벽: 마지막 하루만 없을 때만 그제까지 28일로 한 번 더 묻는다(2026-12-15) ──

    def _window(self, end, drop=(), keyword=None):
        """end 까지 28일의 응답. drop 은 뺄 날의 차례(0 = 첫날 · 27 = 마지막 날)."""
        days = [end - timedelta(days=27 - i) for i in range(28)]
        points = [{"period": day.isoformat(), "ratio": 10 + i} for i, day in enumerate(days) if i not in drop]
        word = keyword or self.keyword
        return {"startDate": days[0].isoformat(), "endDate": end.isoformat(), "timeUnit": "date",
                "results": [{"title": word, "keywords": [word], "data": points}]}

    def _serve(self, by_end):
        self.upstream.reset_mock()
        self.upstream.side_effect = lambda body: by_end.get(body["endDate"], {})

    def _asked(self):
        return [(call.args[0]["startDate"], call.args[0]["endDate"]) for call in self.upstream.call_args_list]

    def test_yesterday_not_published_yet_falls_back_to_the_day_before(self):
        yesterday, day_before = date(2026, 12, 13), date(2026, 12, 12)
        answers = {yesterday.isoformat(): self._window(yesterday, drop={27}),
                   day_before.isoformat(): self._window(day_before)}
        self._serve(answers)
        out = datalab.get_proposal_search_days(self.keyword)
        self.assertEqual((out["startDate"], out["endDate"]), ("2026-11-15", "2026-12-12"))
        self.assertEqual(len(out["days"]), 28)
        self.assertEqual(out["days"][0], {"date": "2026-11-15", "ratio": 10})
        self.assertEqual(out["days"][-1], {"date": "2026-12-12", "ratio": 37})
        # 기간이 하루 앞당겨져도 요일마다 꼭 4번씩이다.
        weekdays = [date.fromisoformat(p["date"]).weekday() for p in out["days"]]
        self.assertEqual(sorted(weekdays.count(w) for w in range(7)), [4] * 7)
        self.assertEqual(self._asked(), [("2026-11-16", "2026-12-13"), ("2026-11-15", "2026-12-12")])
        # 온전한 기간만 그 기간의 열쇠로 기억한다 — 어제까지의 열쇠에 그제까지의 답을 넣지 않는다.
        self.assertEqual(list(self.store), [f"proposal-search-days-v1|2026-12-12|{self.keyword}"])

        # 다시 물으면 어제까지를 또 묻는다(그제까지는 기억해 둔 답). 어제 값이 나오면 바로 어제까지로 돌아간다.
        self.assertEqual(datalab.get_proposal_search_days(self.keyword), out)
        self.assertEqual(self._asked()[2:], [("2026-11-16", "2026-12-13")])
        answers[yesterday.isoformat()] = self._window(yesterday)
        fresh = datalab.get_proposal_search_days(self.keyword)
        self.assertEqual((fresh["startDate"], fresh["endDate"]), ("2026-11-16", "2026-12-13"))
        self.assertEqual(len(self._asked()), 4)

    def test_fallback_is_asked_only_once(self):
        yesterday, day_before = date(2026, 12, 13), date(2026, 12, 12)
        self._serve({yesterday.isoformat(): self._window(yesterday, drop={27}),
                     day_before.isoformat(): self._window(day_before, drop={27}),
                     "2026-12-11": self._window(date(2026, 12, 11))})
        self.assertIsNone(datalab.get_proposal_search_days(self.keyword))
        self.assertEqual(self._asked(), [("2026-11-16", "2026-12-13"), ("2026-11-15", "2026-12-12")])
        self.assertFalse(self.store)

    def test_any_other_gap_does_not_fall_back(self):
        yesterday, day_before = date(2026, 12, 13), date(2026, 12, 12)
        for drop in ({0}, {13}, {26}, {26, 27}, {0, 27}, set(range(28))):
            with self.subTest(drop=sorted(drop)):
                self._serve({yesterday.isoformat(): self._window(yesterday, drop=drop),
                             day_before.isoformat(): self._window(day_before)})
                self.assertIsNone(datalab.get_proposal_search_days(self.keyword))
                self.assertEqual(self._asked(), [("2026-11-16", "2026-12-13")])
                self.assertFalse(self.store)
        # 27줄이어도 같은 날이 두 번 오면(실제로는 이틀이 빈 것) 넘어가지 않는다.
        doubled = self._window(yesterday, drop={27})
        doubled["results"][0]["data"][5] = dict(doubled["results"][0]["data"][4])
        self._serve({yesterday.isoformat(): doubled, day_before.isoformat(): self._window(day_before)})
        self.assertIsNone(datalab.get_proposal_search_days(self.keyword))
        self.assertEqual(len(self._asked()), 1)
        # 28일이 다 왔는데 모두 0 이면 다시 묻지 않는다(빈 날이 아니다).
        zero = self._window(yesterday)
        for p in zero["results"][0]["data"]:
            p["ratio"] = 0
        self._serve({yesterday.isoformat(): zero, day_before.isoformat(): self._window(day_before)})
        self.assertIsNone(datalab.get_proposal_search_days(self.keyword))
        self.assertEqual(len(self._asked()), 1)

    def test_fallback_answer_is_checked_like_the_first(self):
        yesterday, day_before = date(2026, 12, 13), date(2026, 12, 12)
        all_zero = self._window(day_before)
        for p in all_zero["results"][0]["data"]:
            p["ratio"] = 0
        bad_ratio = self._window(day_before)
        bad_ratio["results"][0]["data"][2]["ratio"] = 101
        wrong = [self._window(day_before, keyword="다른 검색어"), self._window(yesterday),
                 self._window(day_before, drop={3}), {}, all_zero, bad_ratio]
        for answer in wrong:
            with self.subTest(answer=str(answer)[:60]):
                self._serve({yesterday.isoformat(): self._window(yesterday, drop={27}),
                             day_before.isoformat(): answer})
                self.assertIsNone(datalab.get_proposal_search_days(self.keyword))
                self.assertEqual(len(self._asked()), 2)
                self.assertFalse(self.store)

class ProposalRefillBudgetTests(unittest.TestCase):
    """맞춤제안서가 쇼핑인사이트를 다시 받을 때의 외부 호출 수 — 재사용 자료가 없고 소분류 결과가 모자란 최악의 경우."""

    def setUp(self):
        self.related = [{"keyword": f"연관어{i}", "totalVolume": 100 - i} for i in range(10)]
        self.enterContext(patch.multiple(datalab, NAVER_CLIENT_ID="synthetic", NAVER_CLIENT_SECRET="synthetic"))
        self.enterContext(patch.object(datalab, "_cache_get", return_value=None))
        self.enterContext(patch.object(datalab, "_cache_set"))
        self.enterContext(patch.object(datalab.time, "sleep"))
        self.enterContext(patch.object(datalab, "datalab_quota_exhausted", return_value=False))
        self.enterContext(patch.object(datalab, "_resolve_subcategory_cid", return_value=("50001234", "예시 소분류")))
        self.upstream = self.enterContext(patch.object(datalab, "_datalab_post", return_value={}))

    def test_default_fetches_everything_as_before(self):
        datalab.analyze_datalab("예시 키워드", "식품", self.related, "예시 중분류", "예시 소분류")
        self.assertEqual(self.upstream.call_count, 8)   # 성별 1 · 연령 1 · 추이 1 · 요일 1 · 분류 인기 키워드 4

    def test_skip_trend_and_weekday_saves_two_calls(self):
        datalab.analyze_datalab("예시 키워드", "식품", self.related, "예시 중분류", "예시 소분류", skip=("trend", "weekday"))
        self.assertEqual(self.upstream.call_count, 6)   # 성별 1 · 연령 1 · 분류 인기 키워드 4
        self.assertEqual([c.args[0] for c in self.upstream.call_args_list][:2],
                         ["category/keyword/gender", "category/keyword/age"])

    def test_category_known_only_when_code_is_found(self):
        self.assertTrue(datalab.category_known("식품"))
        self.assertTrue(datalab.category_known(" 생활/건강 "))
        self.assertFalse(datalab.category_known("가상대분류"))
        self.assertFalse(datalab.category_known(""))
        self.assertFalse(datalab.category_known(None))
        self.assertEqual(datalab._find_category_code("가상대분류"), "50000008")   # 종전 그대로 — 못 찾으면 기본 분류
        self.assertEqual(datalab._find_category_code("식품"), "50000006")


if __name__ == "__main__":
    unittest.main()
