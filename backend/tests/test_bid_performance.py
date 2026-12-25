"""파워링크 순위별 한 달 예상 실적(2026-12-25 대표 지시 「보통 그 키워드로 추정되는 예산」). 네트워크 미사용.

입찰가 줄(position · bid)에 네이버가 알려 주는 한 달 예상 클릭 · 노출 · 광고비를 덧붙인다. 0 은 값이고, 못 받은 것은
0 으로 채우지 않는다. 못 받으면 종전 모양 그대로 나가 이미 쓰는 화면(키워드 분석 · 맞춤제안서)이 달라지지 않는다.
"""
import ast
import random
import sys
import threading
import time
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
        self.untils = []
        self.bids = bids
        self.result = result or (lambda body: {"device": body["device"], "keyword": body["key"],
                                               "estimate": [estimate(b) for b in body["bids"]]})

    def __call__(self, uri, body, timeout=10, until=None):
        self.calls.append((uri, body, timeout))
        self.untils.append(until)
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
        # 클릭과 광고비 중 한쪽만 0 이거나, 전산이 받는 한도를 넘으면 깨진 값이다.
        for row in (dict(good, cost=0), dict(good, clicks=0), dict(good, cost=10 ** 12 + 1), dict(good, impressions=10 ** 12 + 1)):
            out = read(FakeNaver(lambda body, r=row: {"estimate": [r]}))
            self.assertEqual(out["pc"][0], {"position": 1, "bid": 900}, row)
        self.assertEqual(read(FakeNaver(lambda body: {"estimate": [dict(good, cost=10 ** 12)]}))["pc"][0]["cost"], 10 ** 12)
        # 한쪽 기기만 받았으면 받은 쪽에만 붙고, 다 받은 것으로 보지 않는다.
        half = read(FakeNaver(lambda body: {"estimate": [estimate(b) for b in body["bids"]]} if body["device"] == "PC" else {}))
        self.assertIn("cost", half["pc"][0])
        self.assertNotIn("cost", half["mobile"][0])
        self.assertFalse(nc.bid_performance_known(half))

    def test_answers_for_another_question_are_not_used(self):
        rows = lambda body: [estimate(b) for b in body["bids"]]
        for wrong in ({"keyword": "다른낱말"}, {"device": "TABLET"}, {"keyword": 5}):
            out = read(FakeNaver(lambda body, w=wrong: {"device": body["device"], "keyword": body["key"], "estimate": rows(body), **w}))
            self.assertNotIn("cost", out["pc"][0], wrong)
        # 띄어쓰기 · 대소문자만 다르거나, 답에 그 칸이 없으면 그대로 쓴다.
        for same in ({"keyword": "TV 거치대"}, {"device": "pc"}, {"keyword": None}, {"device": None}):
            out = read(FakeNaver(lambda body, s=same: {"keyword": body["key"], "estimate": rows(body), **s}), "tv거치대")
            self.assertIn("cost", out["pc"][0], same)

    def test_conflicting_rows_for_one_bid_are_dropped(self):
        def answer(body):
            return {"estimate": [estimate(b) for b in body["bids"]] + [estimate(900), dict(estimate(700), cost=1)]}
        out = read(FakeNaver(answer))
        self.assertIn("cost", out["pc"][0])                                     # 똑같은 줄이 두 번 온 것은 괜찮다
        self.assertEqual(out["pc"][1], {"position": 2, "bid": 700})              # 값이 다르면 어느 쪽도 쓰지 않는다
        self.assertFalse(nc.bid_performance_known(out))

    def test_one_device_failing_is_not_a_full_answer(self):
        half = {"pc": [dict(estimate(900), position=1)], "mobile": [], "minBid": {}}
        self.assertFalse(nc.bid_performance_known(half))
        self.assertFalse(nc.bid_performance_known({"pc": [], "mobile": half["pc"]}))
        self.assertTrue(nc.bid_performance_known({"pc": half["pc"], "mobile": half["pc"]}))

    def test_slow_bids_skip_the_extra_question(self):
        clock = iter([100, 115.1, 115.2])
        fake = FakeNaver()
        with patch.object(nc.time, "monotonic", lambda: next(clock)):
            out = read(fake)
        self.assertEqual(fake.asked(), [])
        self.assertEqual(out["pc"][0], {"position": 1, "bid": 900})
        self.assertEqual(fake.untils, [125] * 4)

    def test_every_question_shares_one_limit(self):
        fake = FakeNaver()
        with patch.object(nc.time, "monotonic", lambda: 100):
            read(fake)
        self.assertEqual(fake.untils, [125] * 6)

    def test_no_bids_no_question(self):
        fake = FakeNaver(bids={"PC": [], "MOBILE": []})
        self.assertEqual(read(fake), {})
        self.assertEqual(fake.asked(), [])
        self.assertEqual(read(FakeNaver(), "  "), {})
        self.assertFalse(nc.bid_performance_known({}))
        one = FakeNaver(bids={"PC": [], "MOBILE": [300]})
        self.assertEqual(read(one)["mobile"], [dict(estimate(300), position=1)])
        self.assertEqual([body["device"] for body, _ in one.asked()], ["MOBILE"])


class BusyNaverTests(unittest.TestCase):
    """네이버가 요청이 몰렸다(429)고 하면 쉬었다가 두 번까지만 다시 묻는다. 다른 실패는 다시 묻지 않는다."""

    def ask(self, codes):
        waits, asked = [], []

        def post(url, json=None, headers=None, timeout=None):
            self.assertEqual(timeout, (3, 10))
            asked.append(headers["X-Timestamp"])
            code = codes[len(asked) - 1]
            return types.SimpleNamespace(status_code=code, text="busy", json=lambda: {"estimate": [1]})
        with patch.multiple(nc, SEARCHAD_API_KEY="k", SEARCHAD_SECRET_KEY="s", SEARCHAD_CUSTOMER_ID="1"), \
                patch.object(nc.requests, "post", post, create=True), patch.object(nc.time, "sleep", waits.append):
            return nc._searchad_post("/estimate/x", {}), waits, len(asked)

    def test_waits_longer_each_time_then_gives_up(self):
        for codes, answer, calls in (([200], {"estimate": [1]}, 1), ([429, 200], {"estimate": [1]}, 2),
                                     ([429, 429, 200], {"estimate": [1]}, 3), ([429, 429, 429, 200], {}, 3)):
            out, waits, asked = self.ask(codes)
            self.assertEqual((out, asked, len(waits)), (answer, calls, calls - 1), codes)
            for wait, base in zip(waits, nc.SEARCHAD_RETRY_WAITS):
                self.assertTrue(base <= wait <= base * 1.5, waits)

    def test_other_failures_are_not_asked_again(self):
        for code in (400, 403, 500):
            self.assertEqual(self.ask([code, 200]), ({}, [], 1), code)


class SlowNaverTests(unittest.TestCase):
    """네이버가 느리거나 몰려도 전산이 기다리는 30초 전에 끝내고, 그때까지 받은 입찰가는 돌려준다."""

    def ask(self, take):
        """take(주소, 몇 번째 물음) → (답까지 걸리는 시간, 상태). 가짜 시계로 (답, 걸린 시간, 물은 내역)을 낸다."""
        now, asked, naver = [100.0], [], FakeNaver()

        def post(url, json=None, headers=None, timeout=None):
            uri = url.removeprefix("https://api.searchad.naver.com")
            took, code = take(uri, len(asked))
            answered = took <= timeout[1]
            asked.append((uri, json["device"], code if answered else None))
            now[0] += min(took, timeout[1])
            if not answered:
                raise TimeoutError("늦음")
            return types.SimpleNamespace(status_code=code, text="busy", json=lambda: naver(uri, json))

        def sleep(seconds):
            now[0] += seconds
        with patch.multiple(nc, SEARCHAD_API_KEY="k", SEARCHAD_SECRET_KEY="s", SEARCHAD_CUSTOMER_ID="1"), \
                patch.object(nc.requests, "post", post, create=True), \
                patch.object(nc.time, "sleep", sleep), patch.object(nc.time, "monotonic", lambda: now[0]):
            out = nc.get_bid_estimates("보온 물병")
        return out, now[0] - 100, asked

    def test_busy_estimates_still_return_the_bids_in_time(self):
        codes = iter([429, 429, 200, 200])
        out, took, asked = self.ask(lambda uri, _: (4.9, next(codes)) if uri == RESULT else (3.7, 200))
        self.assertLessEqual(took, 25)
        self.assertEqual([r["bid"] for r in out["pc"]], BIDS["PC"])
        self.assertEqual([r["bid"] for r in out["mobile"]], BIDS["MOBILE"])
        self.assertEqual(out["minBid"], {"pc": 70, "mobile": 70})
        self.assertFalse(nc.bid_performance_known(out))
        self.assertEqual([code for uri, _, code in asked if uri == RESULT], [429, None])   # 두 번째 답은 남은 시간보다 늦다

    def test_fast_answers_are_not_affected(self):
        out, took, asked = self.ask(lambda uri, n: (0.2, 429 if n == 4 else 200))
        self.assertTrue(nc.bid_performance_known(out))
        self.assertEqual(len(asked), 7)
        self.assertLess(took, 3)

    def test_no_time_left_means_no_question(self):
        out, took, asked = self.ask(lambda uri, _: (60, 200))
        self.assertEqual((out, len(asked)), ({}, 3))
        self.assertAlmostEqual(took, 25)
        # 입찰가를 묻다가 시간이 다 되어도 먼저 받은 기기의 입찰가는 남는다.
        out, took, asked = self.ask(lambda uri, n: ((9.9, 200) if n < 2 else (60, 200)))
        self.assertEqual(([r["bid"] for r in out["pc"]], out["mobile"], len(asked)), (BIDS["PC"], [], 3))
        self.assertAlmostEqual(took, 25)

    def test_a_retry_that_cannot_finish_is_not_started(self):
        # 23.5초에 몰렸다는 답을 받으면 쉬었다가 다시 물을 시간이 없으므로 쉬지 않고 끝낸다.
        out, took, asked = self.ask(lambda uri, n: ((9.5, 200), (9.5, 200), (4.5, 429))[n] if n < 3 else (0.1, 200))
        self.assertEqual([r["bid"] for r in out["pc"]], BIDS["PC"])
        self.assertEqual([code for _, _, code in asked[:3]], [200, 200, 429])
        self.assertAlmostEqual(took, 23.6)

    def test_any_mix_of_delays_ends_in_time_and_keeps_what_arrived(self):
        dice = random.Random(1225)
        for _ in range(1000):
            slow = dice.choice((0.3, 3, 6, 12))
            with patch.object(nc.logger, "warning"):
                out, took, asked = self.ask(lambda uri, _n: (dice.uniform(0, slow), dice.choice((200, 200, 429, 500))))
            self.assertLessEqual(took, 25.000001, asked)
            for device, key in (("PC", "pc"), ("MOBILE", "mobile")):
                got = any(uri == BID and side == device and code == 200 for uri, side, code in asked)
                self.assertEqual([r["bid"] for r in out.get(key, [])], BIDS[device] if got else [], asked)


class DrippingNaverTests(unittest.TestCase):
    """답을 조금씩 흘려보내면 요청마다 건 시간 제한에 걸리지 않는다. 그래도 정한 시간에 끝내고, 받은 만큼 돌려준다."""

    def ask(self, stuck):
        """stuck(주소, 기기) 이 참인 물음에서 멈춰 선다. (답, 걸린 시간, 멈춘 뒤에 더 물은 수)를 낸다."""
        gate, stopped, naver = threading.Event(), threading.Event(), FakeNaver()

        def post(uri, body, timeout=10, until=None):
            if stuck(uri, body["device"]):
                stopped.set()
                gate.wait(10)
            elif until is not None and time.monotonic() > until:   # 진짜 함수처럼 시간이 지나면 묻지 않는다
                return {}
            return naver(uri, body, timeout, until)
        with patch.object(nc, "_searchad_post", post), patch.object(nc, "BID_TOTAL_WITHIN", 0.3), \
                patch.object(nc.logger, "warning") as warned:
            before, started = set(threading.enumerate()), time.monotonic()
            out = nc.get_bid_estimates("보온 물병")
            took = time.monotonic() - started
            answered, shown = len(naver.calls), repr(out)
            self.assertTrue(stopped.is_set() and warned.called)
            time.sleep(0.05)
            gate.set()
            for left in set(threading.enumerate()) - before:
                self.assertTrue(left.daemon)
                left.join(5)
                self.assertFalse(left.is_alive())
        self.assertEqual(repr(out), shown)   # 돌려준 답은 뒤늦게 온 답으로 바뀌지 않는다
        return out, took, len(naver.calls) - answered

    def test_bids_come_back_while_an_estimate_is_still_dripping(self):
        out, took, late = self.ask(lambda uri, device: uri == RESULT and device == "PC")
        self.assertTrue(0.25 < took < 2, took)
        self.assertEqual([r["bid"] for r in out["pc"]], BIDS["PC"])
        self.assertEqual([r["bid"] for r in out["mobile"]], BIDS["MOBILE"])
        self.assertEqual(out["minBid"], {"pc": 70, "mobile": 70})
        self.assertNotIn("cost", out["pc"][0])
        self.assertFalse(nc.bid_performance_known(out))
        self.assertEqual(late, 1)   # 멈춰 있던 물음 하나만 끝나고 새로 묻지 않는다
        # 한 기기의 예상 실적을 먼저 받았으면 그것까지 돌려준다.
        out, _, _ = self.ask(lambda uri, device: uri == RESULT and device == "MOBILE")
        self.assertIn("cost", out["pc"][0])
        self.assertNotIn("cost", out["mobile"][0])

    def test_one_device_comes_back_while_the_other_is_dripping(self):
        out, took, _ = self.ask(lambda uri, device: uri == BID and device == "MOBILE")
        self.assertLess(took, 2)
        self.assertEqual(([r["bid"] for r in out["pc"]], out["mobile"], out["minBid"]), (BIDS["PC"], [], {"pc": 70}))
        self.assertEqual(self.ask(lambda uri, device: uri == BID)[0], {})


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
        both = [dict(estimate(900), position=1)]
        self.answers = [{"pc": both, "mobile": both, "minBid": {}}]
        self.assertEqual(self.ask(), {"success": True, "data": self.answers[0]})
        self.now += 3599
        self.assertEqual(self.ask(), {"success": True, "data": self.answers[0], "cached": True})
        self.now += 1
        self.ask()
        self.assertEqual(self.reads, 2)

    def test_partial_answer_is_asked_again_soon(self):
        full = [dict(estimate(900), position=1)]
        for i, partial in enumerate(({"pc": [{"position": 1, "bid": 900}], "mobile": full, "minBid": {}},
                                     {"pc": full, "mobile": [], "minBid": {}}), 1):   # 한 기기의 조회가 통째로 실패
            self.answers = [partial]
            self.space["_bid_cache"].clear()
            self.ask()
            self.now += 299
            self.assertTrue(self.ask()["cached"])
            self.now += 1
            self.ask()
            self.assertEqual(self.reads, 2 * i)

    def test_empty_answer_is_never_kept(self):
        self.answers = [{}]
        self.ask()
        self.ask()
        self.assertEqual(self.reads, 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
