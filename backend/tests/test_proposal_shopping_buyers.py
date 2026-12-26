"""메타 광고 제안서 1쪽 고객 구성: 지난달 한 달, 묶음별 비중, 어긋난 답 거절, 한쪽만 실패. 네트워크 미사용."""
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


class ProposalShoppingBuyersTests(unittest.TestCase):
    def setUp(self):
        self.keyword = "스텐 텀블러"
        self.answers = {"gender": self.answer({"f": 100, "m": 25}),
                        "age": self.answer({"10": 10, "20": 40, "30": 100, "40": 30, "50": 15, "60": 5})}
        self.store = {}
        self.enterContext(patch.multiple(datalab, NAVER_CLIENT_ID="synthetic", NAVER_CLIENT_SECRET="synthetic",
                                         datetime=frozen(NEW_YEAR)))
        self.enterContext(patch.object(datalab, "_cache_get", side_effect=self.store.get))
        self.enterContext(patch.object(datalab, "_cache_set", side_effect=self.store.__setitem__))
        self.upstream = self.enterContext(patch.object(
            datalab, "_datalab_post", side_effect=lambda path, body: self.answers[path.rsplit("/", 1)[1]]))

    def answer(self, ratios, start="2025-12-01", end="2025-12-31"):
        return {"startDate": start, "endDate": end, "timeUnit": "month",
                "results": [{"title": self.keyword, "keyword": [self.keyword],
                             "data": [{"period": start, "ratio": r, "group": g} for g, r in ratios.items()]}]}

    def read(self, category="생활/건강"):
        return datalab.get_proposal_shopping_buyers(self.keyword, category)

    def test_last_full_month_shares_and_cache(self):
        got = self.read()
        self.assertEqual((got["source"], got["keyword"], got["category"]),
                         ("NAVER_DATALAB_SHOPPING", self.keyword, "생활/건강"))
        self.assertEqual((got["startDate"], got["endDate"]), ("2025-12-01", "2025-12-31"))
        self.assertEqual(got["gender"], {"male": 20.0, "female": 80.0})
        self.assertEqual(got["ages"], [{"from": 10, "ratio": 5.0}, {"from": 20, "ratio": 20.0},
                                       {"from": 30, "ratio": 50.0}, {"from": 40, "ratio": 15.0},
                                       {"from": 50, "ratio": 7.5}, {"from": 60, "ratio": 2.5}])
        self.assertEqual(self.read(), got)
        body = {"startDate": "2025-12-01", "endDate": "2025-12-31", "timeUnit": "month",
                "category": "50000008", "keyword": self.keyword}
        self.assertEqual([c.args for c in self.upstream.call_args_list],
                         [("category/keyword/gender", body), ("category/keyword/age", body)])
        self.assertEqual(list(self.store), ["proposal-buyers-v1|gender|2025-12|50000008|스텐 텀블러",
                                            "proposal-buyers-v1|age|2025-12|50000008|스텐 텀블러"])

    def test_leap_february(self):
        with patch.object(datalab, "datetime", frozen(datetime(2024, 3, 15, 3, tzinfo=timezone.utc))):
            self.answers = {"gender": self.answer({"f": 100, "m": 100}, "2024-02-01", "2024-02-29"), "age": {}}
            self.assertEqual(self.read()["endDate"], "2024-02-29")

    def test_only_the_failed_half_is_asked_again(self):
        whole, self.answers["age"] = self.answers["age"], {}
        got = self.read()
        self.assertEqual(got["gender"], {"male": 20.0, "female": 80.0})
        self.assertIsNone(got["ages"])
        self.answers["age"] = whole
        self.assertEqual(len(self.read()["ages"]), 6)
        self.assertEqual([c.args[0].rsplit("/", 1)[1] for c in self.upstream.call_args_list],
                         ["gender", "age", "age"])

    def test_missing_age_group_stays_unknown(self):
        self.answers["age"] = self.answer({"20": 50, "30": 100, "40": 50})
        ages = {a["from"]: a["ratio"] for a in self.read()["ages"]}
        self.assertEqual(ages, {10: None, 20: 25.0, 30: 50.0, 40: 25.0, 50: None, 60: None})

    def test_too_few_groups_or_no_clicks_is_no_data(self):
        for gender, age in (({"f": 100}, {"20": 50, "30": 100}), ({"f": 0, "m": 0}, {"20": 0, "30": 0, "40": 0}), ({}, {})):
            with self.subTest(gender=gender, age=age):
                self.answers = {"gender": self.answer(gender), "age": self.answer(age)}
                self.assertIsNone(self.read())
                self.assertFalse(self.store)

    def test_mismatched_answers_are_not_used_or_cached(self):
        self.answers["age"] = {}
        good = self.answers["gender"]
        group, point = good["results"][0], good["results"][0]["data"][0]
        cases = [(good, "startDate", "2025-11-01"), (good, "endDate", "2025-12-30"), (good, "timeUnit", "date"),
                 (good, "results", []), (good, "results", None), (group, "title", "다른 검색어"), (group, "data", None),
                 (point, "ratio", None), (point, "ratio", -1), (point, "ratio", 101), (point, "ratio", True),
                 (point, "ratio", float("nan")), (point, "group", "m"), (point, "group", "x"),
                 (point, "period", "2025-11-01")]
        for target, key, val in cases:
            with self.subTest(key=key, val=val), patch.dict(target, {key: val}):
                self.assertIsNone(self.read())
                self.assertFalse(self.store)

    def test_unknown_category_and_missing_key_are_not_asked(self):
        for category in ("", "없는 분류", "생활"):
            self.assertIsNone(self.read(category))
        with patch.object(datalab, "NAVER_CLIENT_ID", ""):
            self.assertIsNone(self.read())
        self.upstream.assert_not_called()


if __name__ == "__main__":
    unittest.main()
