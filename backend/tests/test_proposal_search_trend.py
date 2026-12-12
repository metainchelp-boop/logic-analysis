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


if __name__ == "__main__":
    unittest.main()
