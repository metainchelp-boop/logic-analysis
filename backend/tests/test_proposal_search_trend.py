"""추이 확정 기간, 같은 검색어 확인, 낮은 값·누락·다른 기간 구분. 네트워크 미사용."""
import sys
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import datalab


class FrozenClock(datetime):
    @classmethod
    def now(cls, tz=None):
        # 서울에서는 2026-01-01. 해가 바뀌는 경계에서도 전날까지 28일이다.
        return datetime(2025, 12, 31, 16, tzinfo=timezone.utc).astimezone(tz)


class ProposalSearchTrendTests(unittest.TestCase):
    def setUp(self):
        self.keyword = "절연 장갑"
        days = [date(2025, 12, 4) + timedelta(days=i) for i in range(28)]
        self.points = [{"period": day.isoformat(), "ratio": int(i / 7) * 10}
                       for i, day in enumerate(days)]
        self.group = {"title": self.keyword, "keywords": [self.keyword], "data": self.points}
        self.response = {"startDate": "2025-12-04", "endDate": "2025-12-31", "timeUnit": "date",
                         "results": [self.group]}
        self.store = {}
        self.enterContext(patch.multiple(datalab, DATALAB_SEARCH_CLIENT_ID="synthetic",
                                         DATALAB_SEARCH_CLIENT_SECRET="synthetic", datetime=FrozenClock))
        self.enterContext(patch.object(datalab, "_cache_get", side_effect=self.store.get))
        self.enterContext(patch.object(datalab, "_cache_set", side_effect=self.store.__setitem__))
        self.upstream = self.enterContext(patch.object(datalab, "_datalab_search_post",
                                                       return_value=self.response))

    def test_verified_four_weeks_one_query_and_cache(self):
        self.points.reverse()
        result = datalab.get_proposal_search_trend(self.keyword)
        self.assertEqual(result["keyword"], self.keyword)
        self.assertEqual(result["source"], "NAVER_DATALAB_SEARCH")
        self.assertEqual((result["startDate"], result["endDate"]), ("2025-12-04", "2025-12-31"))
        self.assertEqual([p["ratio"] for p in result["weeks"]], [0, 10, 20, 30])
        self.assertEqual((result["weeks"][0]["from"], result["weeks"][0]["to"]),
                         ("2025-12-04", "2025-12-10"))
        self.assertEqual(datalab.get_proposal_search_trend(self.keyword), result)
        self.upstream.assert_called_once_with({
            "startDate": "2025-12-04", "endDate": "2025-12-31", "timeUnit": "date",
            "keywordGroups": [{"groupName": self.keyword, "keywords": [self.keyword]}],
        })

    def test_partial_or_mismatched_data_is_not_cached(self):
        cases = [(self.response, "timeUnit", "month"), (self.response, "startDate", "2025-12-05"),
                 (self.group, "keywords", ["다른 검색어"]), (self.group, "title", "다른 검색어"),
                 (self.group, "data", self.points[:-1]), (self.points[1], "ratio", None),
                 (self.points[1], "ratio", -1), (self.points[1], "ratio", float("nan")),
                 (self.points[1], "ratio", True), (self.points[1], "ratio", 101),
                 (self.points[1], "period", self.points[0]["period"])]
        for target, key, val in cases:
            with self.subTest(key=key, val=val), patch.dict(target, {key: val}):
                self.assertIsNone(datalab.get_proposal_search_trend(self.keyword))
                self.assertFalse(self.store)

    def test_missing_response_or_credentials(self):
        self.upstream.return_value = {}
        self.assertIsNone(datalab.get_proposal_search_trend(self.keyword))
        self.upstream.reset_mock()
        with patch.object(datalab, "DATALAB_SEARCH_CLIENT_ID", ""):
            self.assertIsNone(datalab.get_proposal_search_trend(self.keyword))
        self.upstream.assert_not_called()

    # ── 어제 값이 아직 없는 새벽: 마지막 하루만 없을 때만 그제까지 28일로 한 번 더 묻는다 ──

    def _window(self, end, drop=(), keyword=None):
        """end 까지 28일의 응답. drop 은 뺄 날의 차례(0 = 첫날 · 27 = 마지막 날)."""
        days = [end - timedelta(days=27 - i) for i in range(28)]
        points = [{"period": day.isoformat(), "ratio": (i // 7 + 1) * 10}
                  for i, day in enumerate(days) if i not in drop]
        word = keyword or self.keyword
        return {"startDate": days[0].isoformat(), "endDate": end.isoformat(), "timeUnit": "date",
                "results": [{"title": word, "keywords": [word], "data": points}]}

    def _serve(self, by_end):
        self.upstream.reset_mock()
        self.upstream.side_effect = lambda body: by_end.get(body["endDate"], {})

    def _asked(self):
        return [(call.args[0]["startDate"], call.args[0]["endDate"]) for call in self.upstream.call_args_list]

    def test_yesterday_not_published_yet_falls_back_to_the_day_before(self):
        yesterday, day_before = date(2025, 12, 31), date(2025, 12, 30)
        answers = {yesterday.isoformat(): self._window(yesterday, drop={27}),
                   day_before.isoformat(): self._window(day_before)}
        self._serve(answers)
        result = datalab.get_proposal_search_trend(self.keyword)
        self.assertEqual((result["startDate"], result["endDate"]), ("2025-12-03", "2025-12-30"))
        self.assertEqual([p["ratio"] for p in result["weeks"]], [10, 20, 30, 40])
        self.assertEqual([(p["from"], p["to"]) for p in result["weeks"]],
                         [("2025-12-03", "2025-12-09"), ("2025-12-10", "2025-12-16"),
                          ("2025-12-17", "2025-12-23"), ("2025-12-24", "2025-12-30")])
        self.assertEqual(self._asked(), [("2025-12-04", "2025-12-31"), ("2025-12-03", "2025-12-30")])
        # 온전한 기간만 그 기간의 열쇠로 기억한다 — 어제까지의 열쇠에 그제까지의 답을 넣지 않는다.
        self.assertEqual(list(self.store), [f"proposal-search-v1|2025-12-30|{self.keyword}"])

        # 다시 물으면 어제까지를 또 묻는다(그제까지는 기억해 둔 답). 어제 값이 나오면 바로 어제까지로 돌아간다.
        self.assertEqual(datalab.get_proposal_search_trend(self.keyword), result)
        self.assertEqual(self._asked()[2:], [("2025-12-04", "2025-12-31")])
        answers[yesterday.isoformat()] = self._window(yesterday)
        fresh = datalab.get_proposal_search_trend(self.keyword)
        self.assertEqual((fresh["startDate"], fresh["endDate"]), ("2025-12-04", "2025-12-31"))
        self.assertEqual(len(self._asked()), 4)

    def test_fallback_is_asked_only_once(self):
        yesterday, day_before = date(2025, 12, 31), date(2025, 12, 30)
        self._serve({yesterday.isoformat(): self._window(yesterday, drop={27}),
                     day_before.isoformat(): self._window(day_before, drop={27}),
                     "2025-12-29": self._window(date(2025, 12, 29))})
        self.assertIsNone(datalab.get_proposal_search_trend(self.keyword))
        self.assertEqual(self._asked(), [("2025-12-04", "2025-12-31"), ("2025-12-03", "2025-12-30")])
        self.assertFalse(self.store)

    def test_any_other_gap_does_not_fall_back(self):
        yesterday, day_before = date(2025, 12, 31), date(2025, 12, 30)
        for drop in ({0}, {13}, {26}, {26, 27}, {0, 27}, set(range(28))):
            with self.subTest(drop=sorted(drop)):
                self._serve({yesterday.isoformat(): self._window(yesterday, drop=drop),
                             day_before.isoformat(): self._window(day_before)})
                self.assertIsNone(datalab.get_proposal_search_trend(self.keyword))
                self.assertEqual(self._asked(), [("2025-12-04", "2025-12-31")])
                self.assertFalse(self.store)
        # 27줄이어도 같은 날이 두 번 오면(실제로는 이틀이 빈 것) 넘어가지 않는다.
        doubled = self._window(yesterday, drop={27})
        doubled["results"][0]["data"][5] = dict(doubled["results"][0]["data"][4])
        self._serve({yesterday.isoformat(): doubled, day_before.isoformat(): self._window(day_before)})
        self.assertIsNone(datalab.get_proposal_search_trend(self.keyword))
        self.assertEqual(len(self._asked()), 1)

    def test_fallback_answer_is_checked_like_the_first(self):
        yesterday, day_before = date(2025, 12, 31), date(2025, 12, 30)
        wrong = [self._window(day_before, keyword="다른 검색어"), self._window(yesterday),
                 self._window(day_before, drop={3}), {}]
        bad_ratio = self._window(day_before)
        bad_ratio["results"][0]["data"][2]["ratio"] = 101
        for answer in wrong + [bad_ratio]:
            with self.subTest(answer=str(answer)[:60]):
                self._serve({yesterday.isoformat(): self._window(yesterday, drop={27}),
                             day_before.isoformat(): answer})
                self.assertIsNone(datalab.get_proposal_search_trend(self.keyword))
                self.assertEqual(len(self._asked()), 2)
                self.assertFalse(self.store)


if __name__ == "__main__":
    unittest.main()
