"""파워링크 순위별 한 달 예상 실적(2026-12-25 대표 지시 「보통 그 키워드로 추정되는 예산」). 네트워크 미사용.

입찰가 줄(position · bid)에 네이버가 알려 주는 한 달 예상 클릭 · 노출 · 광고비를 덧붙인다. 0 은 값이고, 못 받은 것은
0 으로 채우지 않는다. 못 받으면 종전 모양 그대로 나가 이미 쓰는 화면(키워드 분석 · 맞춤제안서)이 달라지지 않는다.
"""
import ast
import sys
import threading
import types
import unittest
from pathlib import Path
from unittest.mock import patch

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
try:
    import requests  # noqa: F401
except ModuleNotFoundError:
    sys.modules["requests"] = types.ModuleType("requests")
import naver_crawler as nc  # noqa: E402

BID = "/estimate/average-position-bid/keyword"
LOWEST = "/estimate/exposure-minimum-bid/keyword"
RESULT = "/estimate/performance/keyword"
BIDS = {"PC": [900, 700, 530, 530, 400], "MOBILE": [1000, 800, 600, 500, 70]}


def estimate(bid):
    return {"bid": bid, "clicks": bid // 10, "impressions": bid * 5, "cost": bid * 90}


class FakeNaver:
    """검색광고 답을 흉내 내고, 받은 요청을 그대로 적어 둔다."""

    def __init__(self, result=None, bids=BIDS):
        self.calls = []
        self.bids = bids
        self.result = result or (lambda body: {"device": body["device"], "keyword": body["key"],
                                               "estimate": [estimate(b) for b in body["bids"]]})

    def __call__(self, uri, body, timeout=10):
        self.calls.append((uri, body, timeout))
        if uri == BID:
            return {"estimate": [{"position": i + 1, "bid": b} for i, b in enumerate(self.bids[body["device"]])]}
        if uri == LOWEST:
            return {"estimate": [{"bid": 70}]}
        assert uri == RESULT, uri
        return self.result(body)

    def asked(self):
        return [(body, timeout) for uri, body, timeout in self.calls if uri == RESULT]


def read(fake, keyword="보온 물병"):
    with patch.object(nc, "_searchad_post", fake):
        return nc.get_bid_estimates(keyword)


class BidPerformanceTests(unittest.TestCase):
    def test_adds_monthly_estimates_to_each_rank(self):
        fake = FakeNaver()
        out = read(fake)
        self.assertEqual(fake.asked(), [
            ({"device": "PC", "key": "보온물병", "bids": [400, 530, 700, 900]}, 5),   # 같은 입찰가는 한 번만 묻는다
            ({"device": "MOBILE", "key": "보온물병", "bids": [70, 500, 600, 800, 1000]}, 5),
        ])
        self.assertEqual(out["pc"][0], {"position": 1, "bid": 900, "clicks": 90, "impressions": 4500, "cost": 81000})
        # 3위와 4위의 입찰가가 같으면 두 줄 모두 같은 값을 갖는다.
        self.assertEqual({k: v for k, v in out["pc"][2].items() if k != "position"},
                         {k: v for k, v in out["pc"][3].items() if k != "position"})
        self.assertEqual([r["position"] for r in out["mobile"]], [1, 2, 3, 4, 5])
        self.assertEqual(out["minBid"], {"pc": 70, "mobile": 70})
        self.assertTrue(nc.bid_performance_known(out))

    def test_zero_is_a_value(self):
        out = read(FakeNaver(lambda body: {"estimate": [{"bid": b, "clicks": 0, "impressions": 0, "cost": 0}
                                                        for b in body["bids"]]}))
        self.assertEqual(out["mobile"][4], {"position": 5, "bid": 70, "clicks": 0, "impressions": 0, "cost": 0})
        self.assertTrue(nc.bid_performance_known(out))

    def test_missing_estimates_keep_the_old_shape(self):
        old = {"pc": [{"position": i + 1, "bid": b} for i, b in enumerate(BIDS["PC"])],
               "mobile": [{"position": i + 1, "bid": b} for i, b in enumerate(BIDS["MOBILE"])],
               "minBid": {"pc": 70, "mobile": 70}}
        for answer in ({}, None, {"estimate": None}, {"estimate": []}, {"estimate": {}}, {"estimate": "없음"}):
            out = read(FakeNaver(lambda body, a=answer: a))
            self.assertEqual(out, old, answer)
            self.assertFalse(nc.bid_performance_known(out))

    def test_broken_rows_are_dropped_not_zeroed(self):
        good = estimate(900)
        broken = [dict(good, clicks=-1), dict(good, clicks=1.5), dict(good, cost="81000"), dict(good, impressions=True),
                  dict(good, cost=None), {k: v for k, v in good.items() if k != "cost"}, dict(good, bid="900"),
                  dict(good, bid=True), "깨진 줄", None]
        for row in broken:
            out = read(FakeNaver(lambda body, r=row: {"estimate": [r]}))
            self.assertEqual(out["pc"][0], {"position": 1, "bid": 900}, row)
        # 한쪽 기기만 받았으면 받은 쪽에만 붙고, 다 받은 것으로 보지 않는다.
        half = read(FakeNaver(lambda body: {"estimate": [estimate(b) for b in body["bids"]]} if body["device"] == "PC" else {}))
        self.assertIn("cost", half["pc"][0])
        self.assertNotIn("cost", half["mobile"][0])
        self.assertFalse(nc.bid_performance_known(half))

    def test_slow_bids_skip_the_extra_question(self):
        clock = iter([0, 15.1, 15.2])
        fake = FakeNaver()
        with patch.object(nc.time, "monotonic", lambda: next(clock)):
            out = read(fake)
        self.assertEqual(fake.asked(), [])
        self.assertEqual(out["pc"][0], {"position": 1, "bid": 900})

    def test_no_bids_no_question(self):
        fake = FakeNaver(bids={"PC": [], "MOBILE": []})
        self.assertEqual(read(fake), {})
        self.assertEqual(fake.asked(), [])
        self.assertEqual(read(FakeNaver(), "  "), {})
        self.assertFalse(nc.bid_performance_known({}))
        one = FakeNaver(bids={"PC": [], "MOBILE": [300]})
        self.assertEqual(read(one)["mobile"], [dict(estimate(300), position=1)])
        self.assertEqual([body["device"] for body, _ in one.asked()], ["MOBILE"])


class CacheTests(unittest.TestCase):
    """main.py 는 fastapi 가 있어야 불러올 수 있어, 그 함수만 소스에서 꺼내 돌린다."""

    def setUp(self):
        tree = ast.parse((BACKEND / "main.py").read_text(encoding="utf-8"))
        func = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "keyword_bid_estimate")
        func.decorator_list, func.args.defaults = [], [ast.Constant(None)]
        for arg in func.args.args:
            arg.annotation = None
        self.now = 1000.0
        self.answers = []
        self.reads = 0
        module = ast.fix_missing_locations(ast.Module([func], []))
        self.space = {"time": types.SimpleNamespace(time=lambda: self.now), "_bid_cache": {},
                      "_bid_cache_lock": threading.Lock(), "logger": nc.logger}
        exec(compile(module, "main.py", "exec"), self.space)

    def ask(self):
        def fake(_):
            self.reads += 1
            return self.answers[0]
        with patch.object(nc, "get_bid_estimates", fake):
            return self.space["keyword_bid_estimate"](types.SimpleNamespace(keyword="보온 물병"))

    def test_full_answer_is_kept_for_an_hour(self):
        self.answers = [{"pc": [dict(estimate(900), position=1)], "mobile": [], "minBid": {}}]
        self.assertEqual(self.ask(), {"success": True, "data": self.answers[0]})
        self.now += 3599
        self.assertEqual(self.ask(), {"success": True, "data": self.answers[0], "cached": True})
        self.now += 1
        self.ask()
        self.assertEqual(self.reads, 2)

    def test_partial_answer_is_asked_again_soon(self):
        self.answers = [{"pc": [{"position": 1, "bid": 900}], "mobile": [], "minBid": {}}]
        self.ask()
        self.now += 299
        self.assertTrue(self.ask()["cached"])
        self.now += 1
        self.ask()
        self.assertEqual(self.reads, 2)

    def test_empty_answer_is_never_kept(self):
        self.answers = [{}]
        self.ask()
        self.ask()
        self.assertEqual(self.reads, 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
