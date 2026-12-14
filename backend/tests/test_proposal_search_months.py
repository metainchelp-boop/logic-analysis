"""제안서 2쪽 월별 추이: 13개월 확정 기간, 같은 검색어 확인, 빠진 달·다른 기간 구분. 네트워크 미사용."""
import sys
import unittest
from datetime import datetime, timezone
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


# 서울에서는 2026-01-01 01:00. 지난달은 2025-12, 해가 바뀌는 경계.
NEW_YEAR = datetime(2025, 12, 31, 16, tzinfo=timezone.utc)
PERIODS = [f"2024-12-01"] + [f"2025-{m:02d}-01" for m in range(1, 13)]


class ProposalSearchMonthsTests(unittest.TestCase):
    def setUp(self):
        self.keyword = "절연 장갑"
        self.points = [{"period": p, "ratio": 100 if i == 0 else i * 5.04} for i, p in enumerate(PERIODS)]
        self.group = {"title": self.keyword, "keywords": [self.keyword], "data": self.points}
        self.response = {"startDate": "2024-12-01", "endDate": "2025-12-31", "timeUnit": "month",
                         "results": [self.group]}
        self.store = {}
        self.enterContext(patch.multiple(datalab, DATALAB_SEARCH_CLIENT_ID="synthetic",
                                         DATALAB_SEARCH_CLIENT_SECRET="synthetic", datetime=frozen(NEW_YEAR)))
        self.enterContext(patch.object(datalab, "_cache_get", side_effect=self.store.get))
        self.enterContext(patch.object(datalab, "_cache_set", side_effect=self.store.__setitem__))
        self.upstream = self.enterContext(patch.object(datalab, "_datalab_search_post",
                                                       return_value=self.response))

    def test_thirteen_months_one_query_and_cache(self):
        self.points.reverse()
        result = datalab.get_proposal_search_months(self.keyword)
        self.assertEqual(result["source"], "NAVER_DATALAB_SEARCH")
        self.assertEqual(result["timeUnit"], "month")
        self.assertEqual((result["startDate"], result["endDate"]), ("2024-12-01", "2025-12-31"))
        self.assertEqual([m["month"] for m in result["months"]], [p[:7] for p in PERIODS])
        self.assertEqual(result["months"][0]["ratio"], 100)
        self.assertEqual(result["months"][-1]["ratio"], 60.5)
        self.assertEqual(list(self.store), ["proposal-search-month-v1|2025-12|절연 장갑"])
        self.assertEqual(datalab.get_proposal_search_months(self.keyword), result)
        self.upstream.assert_called_once_with({
            "startDate": "2024-12-01", "endDate": "2025-12-31", "timeUnit": "month",
            "keywordGroups": [{"groupName": self.keyword, "keywords": [self.keyword]}],
        })

    def test_leap_february_end_date(self):
        # 서울 2024-03-15 → 지난달 2024-02(말일 29일), 시작 2023-02-01
        with patch.object(datalab, "datetime", frozen(datetime(2024, 3, 15, 3, tzinfo=timezone.utc))):
            self.response.update(startDate="2023-02-01", endDate="2024-02-29")
            periods = [f"2023-{m:02d}-01" for m in range(2, 13)] + ["2024-01-01", "2024-02-01"]
            self.group["data"] = [{"period": p, "ratio": 50 + i} for i, p in enumerate(periods)]
            result = datalab.get_proposal_search_months(self.keyword)
        self.assertEqual(result["months"][-1], {"month": "2024-02", "ratio": 62})
        self.assertEqual(self.upstream.call_args.args[0]["endDate"], "2024-02-29")

    def test_missing_or_mismatched_months_are_not_used_or_cached(self):
        cases = [(self.response, "timeUnit", "date"), (self.response, "startDate", "2025-01-01"),
                 (self.response, "endDate", "2025-12-30"),
                 (self.group, "keywords", ["다른 검색어"]), (self.group, "title", "다른 검색어"),
                 (self.group, "data", self.points[1:]),  # 검색 없는 달이 빠진 응답: 0으로 채우지 않는다
                 (self.points[1], "ratio", None), (self.points[1], "ratio", -1),
                 (self.points[1], "ratio", float("nan")), (self.points[1], "ratio", True),
                 (self.points[1], "ratio", 101), (self.points[1], "period", PERIODS[0]),
                 (self.points[1], "period", "2025-01-15")]
        for target, key, val in cases:
            with self.subTest(key=key, val=val), patch.dict(target, {key: val}):
                self.assertIsNone(datalab.get_proposal_search_months(self.keyword))
                self.assertFalse(self.store)

    def test_all_zero_is_not_a_trend(self):
        for point in self.points:
            point["ratio"] = 0
        self.assertIsNone(datalab.get_proposal_search_months(self.keyword))
        self.assertFalse(self.store)

    def test_values_that_round_to_zero_are_not_a_trend(self):
        # 내보내는 소수 첫째 자리가 모두 0.0이면 서버가 거절하는 것과 같게 원천에서도 거절·미캐시.
        for point in self.points:
            point["ratio"] = 0.04
        self.assertIsNone(datalab.get_proposal_search_months(self.keyword))
        self.assertFalse(self.store)
        self.points[3]["ratio"] = 0.05
        self.assertEqual(max(m["ratio"] for m in datalab.get_proposal_search_months(self.keyword)["months"]), 0.1)

    def test_missing_response_or_credentials(self):
        self.upstream.return_value = {}
        self.assertIsNone(datalab.get_proposal_search_months(self.keyword))
        self.upstream.reset_mock()
        with patch.object(datalab, "DATALAB_SEARCH_CLIENT_ID", ""):
            self.assertIsNone(datalab.get_proposal_search_months(self.keyword))
        self.assertIsNone(datalab.get_proposal_search_months("   "))
        self.upstream.assert_not_called()


if __name__ == "__main__":
    unittest.main()
