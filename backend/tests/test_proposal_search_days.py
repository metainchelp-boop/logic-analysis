"""맞춤제안서 요일별 검색 지수: 통합검색 일별 28일(어제까지 꼭 4주). 빠진 날·다른 기간·다른 검색어 구분. 네트워크 미사용."""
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


if __name__ == "__main__":
    unittest.main()
