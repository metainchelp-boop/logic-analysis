"""회귀 — 데이터랩 결과 재사용을 일꾼 5개가 나눠 쓴다 · 24시간 (대표 확정 2026-09-23 · 결정 C)

지키는 것:
  ① datalab_cache — 넣은 값을 다시 꺼낸다 · 24시간 지나면 안 꺼낸다 · 빈값은 넣지 않는다 ·
     한글 그대로 · 7일 넘은 줄은 지운다 · DB 가 고장 나도 예외를 밖으로 안 낸다.
  ② datalab._cache_get/_cache_set — **다른 일꾼(메모리가 빈 쪽)도 보관함에서 꺼낸다** ·
     보관함에서 꺼낸 값은 **보관 시각 그대로** 메모리에 들어간다(이틀 묵은 값 방지).
  ③ analyze_datalab — 두 번째 일꾼은 네이버를 **한 번도 안 부른다** · 실패(빈값) 지표는 보관하지 않아
     다음 호출이 다시 묻는다.
  ④ 한도 소진 표시 — 한 일꾼이 받으면 다른 일꾼도 자정까지 멈춘다.
  ⑤ 재사용 기간 상수 24시간 · 플레이스 검색트렌드는 두 축이 다 찬 결과만 보관함에 굳힌다(소스).

⚠️ 실제 모듈을 임시 파일 DB 로 돌린다(가짜 흉내가 아니다). 네이버 호출 함수만 세는 가짜로 바꾼다.
"""
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
BACKEND = os.path.dirname(HERE)
ROOT = os.path.dirname(BACKEND)
sys.path.insert(0, BACKEND)

TMP = tempfile.mkdtemp(prefix="dlcache_")
os.environ["DB_PATH"] = os.path.join(TMP, "t.db")
os.environ.setdefault("NAVER_CLIENT_ID", "test-id")
os.environ.setdefault("NAVER_CLIENT_SECRET", "test-secret")

passed = failed = 0


def ok(name, cond, extra=""):
    global passed, failed
    if cond:
        passed += 1; print(f"  PASS  {name}")
    else:
        failed += 1; print(f"  FAIL  {name}{(' — ' + extra) if extra else ''}")


import datalab_cache as dc  # noqa: E402
import datalab  # noqa: E402


def fresh_worker():
    """다른 일꾼 흉내 — 그 일꾼의 메모리는 비어 있고, 한도 표시도 아직 모른다."""
    datalab._cache.clear()
    datalab._quota_block_until[0] = 0.0
    dc._quota_seen["at"] = 0.0
    dc._quota_seen["until"] = 0.0


print("== ① 보관함 자체 ==")
now = 1_800_000_000.0
ok("넣은 값을 꺼낸다(한글 그대로)",
   dc.put("k1", {"label": "여성", "ratio": 61.5}, now=now) and dc.get("k1", now=now + 60) == {"label": "여성", "ratio": 61.5})
ok("24시간 안이면 꺼낸다", dc.get("k1", now=now + 23 * 3600) is not None)
ok("24시간 지나면 안 꺼낸다", dc.get("k1", now=now + 24 * 3600) is None)
ok("빈 dict 는 넣지 않는다", dc.put("k_empty", {}, now=now) is False and dc.get("k_empty", now=now) is None)
ok("None 은 넣지 않는다", dc.put("k_none", None, now=now) is False)
v, at = dc.lookup("k1", now=now + 10)
ok("lookup 이 보관 시각을 돌려준다", at == now, f"at={at}")
dc.put("k1", {"ratio": 1}, now=now + 100)
ok("같은 키는 덮어쓴다", dc.get("k1", now=now + 101) == {"ratio": 1})
dc.put("old", {"x": 1}, now=now - 8 * 24 * 3600)
dc._last_prune[0] = 0.0
dc.put("trigger", {"x": 2}, now=now)
ok("7일 넘은 줄은 지운다", dc.lookup("old", ttl=10 ** 9, now=now)[0] is None)
ok("지우기가 방금 넣은 줄은 남긴다", dc.get("trigger", now=now) == {"x": 2})

print("== ② 일꾼 사이 나눠 쓰기 ==")
fresh_worker()
datalab._cache_set("kw|500|#gender", {"female": 70, "male": 30})
fresh_worker()   # 다른 일꾼 — 메모리 빔
ok("다른 일꾼도 보관함에서 꺼낸다", datalab._cache_get("kw|500|#gender") == {"female": 70, "male": 30})
ok("꺼낸 값이 그 일꾼 메모리에도 들어간다", "kw|500|#gender" in datalab._cache)

old = time.time() - 23 * 3600
dc.put("kw|500|#age", {"ages": [1]}, now=old)
fresh_worker()
datalab._cache_get("kw|500|#age")
ent = datalab._cache.get("kw|500|#age") or {}
ok("보관함에서 꺼낸 값은 보관 시각 그대로 메모리에 들어간다(이틀 묵은 값 방지)",
   abs(ent.get("ts", 0) - old) < 1, f"ts={ent.get('ts')} old={old}")
fresh_worker()
dc.put("kw|500|#stale", {"a": 1}, now=time.time() - 25 * 3600)
ok("보관함의 24시간 지난 값은 안 꺼낸다", datalab._cache_get("kw|500|#stale") is None)

print("== ③ analyze_datalab — 두 번째 일꾼은 네이버를 안 부른다 ==")
calls = {"gender": 0, "age": 0, "trend": 0, "weekday": 0}


def fake(name, value):
    def f(*a, **k):
        calls[name] += 1
        return value
    return f


datalab.get_gender_ratio = fake("gender", {"female": 55, "male": 45})
datalab.get_age_ratio = fake("age", {})          # 실패(빈값) — 보관하지 않아야 한다
datalab.get_trend_24m = fake("trend", {"months": [{"period": "2026-08", "ratio": 50}], "allMonths": []})
datalab.get_weekday_pattern = fake("weekday", {"days": [1, 2, 3]})
datalab.get_season_prediction = lambda t: {}
datalab.get_yoy_growth_from_trend = lambda t: {}
datalab._paced = None
_real_sleep = datalab.time.sleep
datalab.time.sleep = lambda s: None
try:
    fresh_worker()
    r1 = datalab.analyze_datalab("재사용시험키워드", "식품")
    first = dict(calls)
    fresh_worker()   # 다른 일꾼
    r2 = datalab.analyze_datalab("재사용시험키워드", "식품")
    second = {k: calls[k] - first[k] for k in calls}
finally:
    datalab.time.sleep = _real_sleep
ok("첫 일꾼은 지표마다 한 번씩 묻는다", first == {"gender": 1, "age": 1, "trend": 1, "weekday": 1}, str(first))
ok("두 번째 일꾼은 성공한 지표를 다시 묻지 않는다",
   second["gender"] == 0 and second["trend"] == 0 and second["weekday"] == 0, str(second))
ok("실패(빈값)한 지표는 보관하지 않아 다시 묻는다", second["age"] == 1, str(second))
ok("두 번째 결과도 같은 값을 준다", r2.get("gender") == r1.get("gender") and r2.get("trend") == r1.get("trend"))

print("== ④ 한도 소진 표시를 나눠 쓴다 ==")
fresh_worker()
datalab._mark_quota_exhausted()
ok("표시한 일꾼은 멈춘다", datalab.datalab_quota_exhausted())
fresh_worker()   # 다른 일꾼 — 자기 메모리엔 표시가 없다
ok("다른 일꾼도 멈춘다(보관함에서 읽음)", datalab.datalab_quota_exhausted())
dc.put(dc.QUOTA_KEY, {"until": time.time() - 5})
fresh_worker()
ok("자정이 지나면(표시 시각 지남) 다시 부른다", not datalab.datalab_quota_exhausted())

print("== ⑤ 상수 · 소스 배선 ==")
ok("재사용 기간 24시간(메모리)", datalab.CACHE_TTL == 24 * 3600, str(datalab.CACHE_TTL))
ok("재사용 기간 24시간(보관함)", dc.TTL_SECONDS == 24 * 3600)
src = open(os.path.join(BACKEND, "datalab.py"), encoding="utf-8").read()
ok("플레이스 검색트렌드는 두 축이 다 찬 것만 보관함에 굳힌다",
   '_cache_set(ck, out, shared=("months" in out and "weekdays" in out))' in src)
ok("datalab 이 보관함을 못 불러와도 돈다(import 실패 방어)", "except Exception:          # 보관함 모듈이 없어도" in src)

print("== ⑥ 보관함 고장에도 예외를 밖으로 안 낸다 ==")
os.environ["DB_PATH"] = os.path.join(TMP, "없는폴더", "x", "t.db")
try:
    a = dc.put("z", {"a": 1})
    b = dc.get("z")
    fresh_worker()
    datalab._cache_set("z2", {"a": 2})
    c = datalab._cache_get("z2")
    ok("쓰기 실패는 False · 읽기 실패는 None", a is False and b is None)
    ok("datalab 은 메모리만으로 계속 돈다", c == {"a": 2})
except Exception as e:
    ok("보관함 고장이 예외로 새지 않는다", False, repr(e))
finally:
    os.environ["DB_PATH"] = os.path.join(TMP, "t.db")

print("== ⑦ 트렌드 전용 키는 한도 표시를 따로 쓴다 (2026-12-16) ==")
# 그날 운영: 쇼핑인사이트(기본 키) 1000/1000 · 트렌드(전용 키) 200 — 그런데 함께 쓰던 표시 때문에
# 트렌드 호출이 아예 나가지 않아 제안서 4주·13개월 추이가 하루 종일 비었다.


class _Resp:
    def __init__(self, code, text="", body=None):
        self.status_code, self.text, self._body = code, text, body if body is not None else {}

    def json(self):
        return self._body


def fresh_search_worker():
    fresh_worker()
    datalab._search_quota_block_until[0] = 0.0
    dc._search_quota_seen["at"] = 0.0
    dc._search_quota_seen["until"] = 0.0


def clear_all_marks():
    dc.put(dc.QUOTA_KEY, {"until": time.time() - 5})
    dc.put(dc.SEARCH_QUOTA_KEY, {"until": time.time() - 5})
    fresh_search_worker()


_real_post = datalab.requests.post
_orig_trend_id = datalab.DATALAB_SEARCH_CLIENT_ID
sent = []
try:
    datalab.DATALAB_SEARCH_CLIENT_ID = "separate-trend-id"
    clear_all_marks()
    datalab._mark_quota_exhausted()  # 쇼핑인사이트 1000/1000
    datalab.requests.post = lambda url, **kw: (sent.append(url), _Resp(200, body={"results": []}))[1]
    ok("전용 키: 쇼핑인사이트 한도가 차도 트렌드는 막히지 않는다", not datalab.search_quota_exhausted())
    datalab._datalab_search_post({"x": 1})
    ok("전용 키: 트렌드는 실제로 네이버를 부른다", sent == [datalab.DATALAB_SEARCH_URL], str(sent))
    ok("전용 키: 쇼핑인사이트 표시는 그대로 남는다", datalab.datalab_quota_exhausted())

    clear_all_marks()
    datalab.requests.post = lambda url, **kw: _Resp(
        429, '{"errorMessage":"{count/quota=1000/1000} : Query limit exceeded.","errorCode":"010"}')
    datalab._datalab_search_post({"x": 1})
    ok("전용 키 한도가 차면 트렌드만 멈춘다", datalab.search_quota_exhausted())
    ok("그때 쇼핑인사이트는 멈추지 않는다", not datalab.datalab_quota_exhausted())
    fresh_search_worker()  # 다른 일꾼 — 자기 메모리엔 표시가 없다
    ok("다른 일꾼도 트렌드 표시를 보관함에서 읽는다", datalab.search_quota_exhausted())

    datalab.DATALAB_SEARCH_CLIENT_ID = datalab.NAVER_CLIENT_ID  # 같은 키 = 같은 한도
    clear_all_marks()
    datalab._mark_quota_exhausted()
    sent.clear()
    datalab.requests.post = lambda url, **kw: (sent.append(url), _Resp(200))[1]
    ok("같은 키: 쇼핑인사이트 한도가 차면 트렌드도 멈춘다(종전 그대로)", datalab.search_quota_exhausted())
    datalab._datalab_search_post({"x": 1})
    ok("같은 키: 그때는 네이버를 부르지 않는다", sent == [], str(sent))

    clear_all_marks()
    datalab._mark_search_quota_exhausted()
    ok("같은 키: 트렌드 한도 초과는 공용 표시로 적는다", datalab.datalab_quota_exhausted())
except Exception as e:
    ok("⑦ 시험이 예외 없이 돈다", False, repr(e))
finally:
    datalab.requests.post = _real_post
    datalab.DATALAB_SEARCH_CLIENT_ID = _orig_trend_id
    clear_all_marks()

print("== ⑧ 일일 한도(010)는 본문 JSON 의 errorCode 로 가른다 (2026-12-16 독립 확인 지적) ==")
import json as _json  # noqa: E402


class _JResp:
    """본문 글자를 그대로 json.loads 하는 응답(네이버가 공백을 넣어 보내는 경우까지)."""

    def __init__(self, code, text):
        self.status_code, self.text = code, text

    def json(self):
        return _json.loads(self.text)


SPACED_010 = '{"errorCode": "010", "errorMessage": "일일 요청 한도를 초과했습니다."}'
_real_sleep2 = datalab.time.sleep
calls = []
try:
    datalab.time.sleep = lambda s: None
    datalab.DATALAB_SEARCH_CLIENT_ID = "separate-trend-id"

    clear_all_marks()
    datalab.requests.post = lambda url, **kw: (calls.append(url), _JResp(429, SPACED_010))[1]
    datalab._datalab_search_post({"x": 1})
    ok("트렌드: 공백 있는 010 은 한 번만 묻고 멈춘다", len(calls) == 1, str(len(calls)))
    ok("트렌드: 그 뒤로 트렌드 표시가 선다", datalab.search_quota_exhausted())
    calls.clear()
    datalab._datalab_search_post({"x": 1})
    ok("트렌드: 다음 조회는 네이버를 부르지 않는다", calls == [], str(len(calls)))

    clear_all_marks(); calls.clear()
    datalab.requests.post = lambda url, **kw: (calls.append(url), _JResp(429, '{"errorCode": "012", "errorMessage": "rate"}'))[1]
    datalab._datalab_search_post({"x": 1})
    ok("트렌드: 일시 429(010 아님)는 표시 없이 다시 묻는다(3번)", len(calls) == 3 and not datalab.search_quota_exhausted(),
       str(len(calls)))

    clear_all_marks(); calls.clear()
    datalab.requests.post = lambda url, **kw: (calls.append(url), _JResp(429, SPACED_010))[1]
    datalab._datalab_post("categories", {"x": 1})
    ok("쇼핑인사이트: 공백 있는 010 도 한 번만 묻고 멈춘다", len(calls) == 1 and datalab.datalab_quota_exhausted(),
       str(len(calls)))

    # 맨 위 errorCode 가 012(초당 제한)면 문구에 「쿼리 한도」·「Query limit exceeded」가 있어도 일일 소진이 아니다.
    RATE_012 = [
        '{"errorCode":"012","errorMessage":"초당 쿼리 한도를 초과했습니다."}',
        '{"errorCode":"012","errorMessage":"Query limit exceeded per second."}',
        '{"errorCode":"012","errorMessage":"rate","detail":{"errorCode":"010"}}',
    ]
    for i, body in enumerate(RATE_012, 1):
        clear_all_marks(); calls.clear()
        datalab.requests.post = lambda url, _b=body, **kw: (calls.append(url), _JResp(429, _b))[1]
        datalab._datalab_search_post({"x": 1})
        ok(f"트렌드: 012 경계 {i} — 표시 없이 다시 묻는다(3번)",
           len(calls) == 3 and not datalab.search_quota_exhausted(), str(len(calls)))
        clear_all_marks(); calls.clear()
        datalab._datalab_post("categories", {"x": 1})
        ok(f"쇼핑인사이트: 012 경계 {i} — 표시 없이 다시 묻는다(4번)",
           len(calls) == 4 and not datalab.datalab_quota_exhausted(), str(len(calls)))

    clear_all_marks(); calls.clear()
    datalab.requests.post = lambda url, **kw: (calls.append(url), _JResp(429, "Query limit exceeded. (not json)"))[1]
    datalab._datalab_search_post({"x": 1})
    ok("본문이 JSON 이 아니어도 종전 문구로 가른다", len(calls) == 1 and datalab.search_quota_exhausted(), str(len(calls)))

    clear_all_marks(); calls.clear()
    datalab.requests.post = lambda url, **kw: (calls.append(url), _JResp(
        429, '{"errorMessage":"{count/quota=1000/1000} : Query limit exceeded. (쿼리 한도를 초과했습니다.)","errorCode":"010"}'))[1]
    datalab._datalab_search_post({"x": 1})
    ok("12/16 운영 응답 그대로도 한 번에 멈춘다", len(calls) == 1 and datalab.search_quota_exhausted(), str(len(calls)))
except Exception as e:
    ok("⑧ 시험이 예외 없이 돈다", False, repr(e))
finally:
    datalab.time.sleep = _real_sleep2
    datalab.requests.post = _real_post
    datalab.DATALAB_SEARCH_CLIENT_ID = _orig_trend_id
    clear_all_marks()

print(f"\n결과: {passed} 통과 · {failed} 실패")
sys.exit(1 if failed else 0)
