"""일꾼 교체 연쇄 막기 — 회귀 시험 (2026-12-01 대표 「원인 고쳐」)

무엇을 막는가 — **직원 요청이 중간에 끊기는 일꾼 교체.**
운영 기록(11/29~11/30 · 읽기 전용 진단): uvicorn 일꾼 교체 7회 · 충돌 0 · 메모리 부족 0 ·
컨테이너 재시작 0. 그때마다 순위 개요 · 정리함 · 상세페이지 분석 · 업체 찾기 요청이 끊겼다.

  ① uvicorn 0.30.6 은 일꾼이 **5초** 안에 생존 확인에 답하지 않으면 죽인다(원본 코드 확인).
     → serve.py 가 그 기본값만 30초로 바꾼다.
     ⚠️ 말로만 확인하지 않는다 — **실제로 서버를 띄우고 일꾼 하나를 8초 멈춰(SIGSTOP)** 본다.
        serve.py 로 띄우면 살아남고, 그냥 uvicorn 으로 띄운 대조군은 죽어야 한다
        (대조군이 안 죽으면 이 시험이 아무것도 못 잡는다는 뜻이다).
  ② 교체된 일꾼도 lifespan 의 「시작 시 백업」(DB 2.7GB 복사 · 압축 · 검증)을 돌려
     **다른 일꾼까지 또 죽었다**(11/29 16:20:37 → 16:21:37 · 11/30 11:29:17 → 11:29:52).
     → 서버(부모)가 뜬 지 10분이 넘었으면 일꾼 교체로 보고 건너뛴다. 못 재면 종전대로 백업.
  ③ 분석 저장(/api/cd/analyze)이 상세 HTML(업체당 1MB 안팎)을 **업체 표에 다시** 써 넣었다.
     8/30 에 등록 경로만 옆 표로 옮기고 이 경로가 남았다 → 옆 표 함수(set_html)로.

⚠️ ①의 서버 시험에는 uvicorn==0.30.6 이 필요하다(배포 게이트가 이 단계에서 설치한다).
   ②③은 표준 라이브러리만 쓴다(배포 게이트에 fastapi 가 없어 main.py 를 import 할 수 없다 —
   test_backup_lock.py 와 같은 방식으로 함수 본문을 떼어 실행한다).
"""
import ast
import importlib
import os
import re
import signal
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import types

HERE = os.path.dirname(os.path.abspath(__file__))
BACKEND = os.path.dirname(HERE)
ROOT = os.path.dirname(BACKEND)
sys.path.insert(0, BACKEND)

_pass = _fail = 0


def ok(name, cond, note=""):
    global _pass, _fail
    if cond:
        _pass += 1
        print(f"  PASS  {name}")
    else:
        _fail += 1
        print(f"  FAIL  {name}" + (f"  — {note}" if note else ""))


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
        return f.read()


def _func_src(src, name):
    for n in ast.walk(ast.parse(src)):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name:
            return ast.get_source_segment(src, n) or ""
    return ""


# ==================================================================
# ① 일꾼 생존 확인 30초 — 판 고정 · 기본값 · 실제 서버
# ==================================================================
def _pinned_uvicorn():
    m = re.search(r"^uvicorn(?:\[[^\]]*\])?==([0-9.]+)\s*$", read("backend", "requirements.txt"), re.M)
    return m.group(1) if m else None


def test_pin_and_wiring():
    pinned = _pinned_uvicorn()
    src = read("backend", "serve.py")
    m = re.search(r'^EXPECTED_UVICORN\s*=\s*"([^"]+)"', src, re.M)
    ok("requirements.txt 가 uvicorn 판을 고정한다", pinned is not None)
    ok(f"serve.py 가 기대하는 판({m.group(1) if m else '?'})이 고정 판({pinned})과 같다",
       bool(m) and m.group(1) == pinned,
       "판을 올리면 내부(Process.is_alive)가 바뀔 수 있다 — serve.py 를 다시 볼 것")
    t = re.search(r"^WORKER_HEALTHCHECK_TIMEOUT\s*=\s*([0-9.]+)", src, re.M)
    ok("생존 확인 시간이 5초보다 길고 60초보다 짧다(nginx 기본 응답 대기 60초)",
       bool(t) and 5 < float(t.group(1)) < 60, t.group(0) if t else "없음")
    dk = read("backend", "Dockerfile")
    cmd = re.search(r"CMD\s*\[(.*?)\]", dk, re.S)
    ok("배포 Dockerfile 이 serve.py 로 띄운다", bool(cmd) and '"serve.py"' in cmd.group(1),
       cmd.group(1)[:120] if cmd else "CMD 없음")
    ok("serve.py 는 인자를 그대로 uvicorn.main 에 넘긴다", "uvicorn.main(args=argv)" in src)


def test_patch_default():
    try:
        import uvicorn
        from uvicorn.supervisors import multiprocess as mp
    except Exception as e:
        ok("uvicorn 을 불러올 수 있다(게이트가 0.30.6 을 설치한다)", False, repr(e))
        return
    ok(f"설치된 uvicorn 이 고정 판이다({uvicorn.__version__})", uvicorn.__version__ == _pinned_uvicorn())
    import inspect
    orig = mp.Process.is_alive
    try:
        serve = importlib.import_module("serve")
        importlib.reload(serve)
        mp.Process.is_alive = orig
        ok("판이 맞으면 바꾼다", serve.patch_worker_healthcheck() is True)
        d = inspect.signature(mp.Process.is_alive).parameters["timeout"].default
        ok(f"기본 생존 확인 시간 = {d}초", d == serve.WORKER_HEALTHCHECK_TIMEOUT)
        ok("두 번 불러도 겹쳐 감싸지 않는다", serve.patch_worker_healthcheck() is True
           and inspect.signature(mp.Process.is_alive).parameters["timeout"].default == d)

        # 판이 다르면 손대지 않는다
        mp.Process.is_alive = orig
        real_ver = uvicorn.__version__
        uvicorn.__version__ = "9.9.9"
        try:
            ok("판이 다르면 바꾸지 않는다", serve.patch_worker_healthcheck() is False)
            ok("…그때 원래 함수 그대로다", mp.Process.is_alive is orig)
        finally:
            uvicorn.__version__ = real_ver
    finally:
        mp.Process.is_alive = orig


_APP = '''
import os
_d = os.environ["WRG_PIDDIR"]
with open(os.path.join(_d, str(os.getpid())), "w") as _f:
    _f.write(str(os.getppid()))

async def app(scope, receive, send):
    if scope["type"] != "http":
        return
    await send({"type": "http.response.start", "status": 200, "headers": [(b"content-type", b"text/plain")]})
    await send({"type": "http.response.body", "body": b"ok"})
'''


def _free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def _alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    # 좀비(죽었는데 아직 안 거둔 것)는 산 것으로 치지 않는다
    try:
        with open(f"/proc/{pid}/stat") as f:
            return f.read().rsplit(")", 1)[1].split()[0] != "Z"
    except Exception:
        return True


def _run_and_freeze(launcher, stop_sec=8.0):
    """서버를 일꾼 2개로 띄우고 일꾼 하나를 stop_sec 초 멈췄다 푼다.

    돌려주는 값: (일꾼이 살아남았나, 「죽음」 줄이 찍혔나, 서버 출력 일부)
    """
    with tempfile.TemporaryDirectory() as d:
        piddir = os.path.join(d, "pids")
        os.makedirs(piddir)
        with open(os.path.join(d, "wrg_app.py"), "w") as f:
            f.write(_APP)
        port = _free_port()
        env = dict(os.environ, WRG_PIDDIR=piddir, PYTHONUNBUFFERED="1")
        args = ["wrg_app:app", "--app-dir", d, "--host", "127.0.0.1", "--port", str(port),
                "--workers", "2", "--lifespan", "off", "--log-level", "info"]
        log_path = os.path.join(d, "server.log")
        with open(log_path, "w") as log:
            proc = subprocess.Popen(launcher + args, stdout=log, stderr=subprocess.STDOUT, env=env, cwd=d)
        try:
            workers = []
            deadline = time.time() + 30
            while time.time() < deadline:
                workers = []
                for name in os.listdir(piddir):
                    try:
                        with open(os.path.join(piddir, name)) as f:
                            if f.read().strip() == str(proc.pid):
                                workers.append(int(name))
                    except Exception:
                        pass
                if len(workers) >= 2:
                    break
                if proc.poll() is not None:
                    break
                time.sleep(0.2)
            if len(workers) < 2:
                return None, None, open(log_path).read()
            time.sleep(1.0)                 # 생존 확인이 한 바퀴 돌게 둔다
            victim = sorted(workers)[0]
            os.kill(victim, signal.SIGSTOP)  # 디스크 · 스왑에 묶여 몇 초 멈춘 일꾼과 같은 상태
            time.sleep(stop_sec)
            try:
                os.kill(victim, signal.SIGCONT)
            except ProcessLookupError:
                pass
            time.sleep(2.0)
            survived = _alive(victim)
            out = open(log_path).read()
            died_line = f"Child process [{victim}] died" in out
            return survived, died_line, out
        finally:
            try:
                proc.send_signal(signal.SIGTERM)
                proc.wait(timeout=15)
            except Exception:
                proc.kill()
                proc.wait(timeout=5)


def test_real_server_freeze():
    try:
        import uvicorn  # noqa: F401
    except Exception as e:
        ok("uvicorn 을 불러올 수 있다(게이트가 0.30.6 을 설치한다)", False, repr(e))
        return
    if not hasattr(signal, "SIGSTOP"):
        ok("이 환경에서 일꾼을 멈춰 볼 수 있다(SIGSTOP)", False)
        return

    survived, died, out = _run_and_freeze([sys.executable, os.path.join(BACKEND, "serve.py")])
    tail = (out or "")[-1500:]
    ok("serve.py 로 띄운 서버가 일꾼 2개로 떴다", survived is not None, tail)
    if survived is not None:
        ok("8초 멈춘 일꾼이 살아남는다(serve.py · 30초)", survived, tail)
        ok("…「Child process … died」 줄이 없다", not died, tail)
        ok("…실행기 표지 줄이 찍힌다(배포 뒤 확인용)", "[serve] 일꾼 생존 확인 30초" in out, tail)

    # 대조군 — 그냥 uvicorn(5초)이면 같은 8초에 죽어야 한다. 안 죽으면 이 시험은 아무것도 못 잡는다.
    c_survived, c_died, c_out = _run_and_freeze([sys.executable, "-m", "uvicorn"])
    c_tail = (c_out or "")[-1500:]
    ok("대조군(그냥 uvicorn)도 일꾼 2개로 떴다", c_survived is not None, c_tail)
    if c_survived is not None:
        ok("대조군: 8초 멈춘 일꾼이 죽는다(5초) — 운영에서 본 바로 그 장면", (not c_survived) and c_died, c_tail)


# ==================================================================
# ② 일꾼 교체 기동이면 시작 시 백업을 건너뛴다
# ==================================================================
def _fake_proc(root, ppid, comm, start_ticks, uptime):
    os.makedirs(os.path.join(root, str(ppid)), exist_ok=True)
    # 3번째 칸(state)부터 22번째 칸(starttime)까지 — starttime 앞에 18칸
    rest = ["S"] + ["0"] * 18 + [str(start_ticks)] + ["0"] * 10
    with open(os.path.join(root, str(ppid), "stat"), "w") as f:
        f.write(f"{ppid} ({comm}) " + " ".join(rest) + "\n")
    with open(os.path.join(root, "uptime"), "w") as f:
        f.write(f"{uptime} 12345.00\n")


def test_respawn_rule():
    import db_backup as b
    hz = os.sysconf("SC_CLK_TCK") if hasattr(os, "sysconf") else 100
    with tempfile.TemporaryDirectory() as d:
        _fake_proc(d, 1, "python serve.py (x) y", start_ticks=1000 * hz, uptime=1000 + 3600)
        age = b.parent_age_seconds(proc_root=d, ppid=1)
        ok("부모 나이를 잰다(이름에 공백 · 괄호가 있어도)", age is not None and abs(age - 3600) < 1, str(age))
        _fake_proc(d, 2, "uvicorn", start_ticks=5000 * hz, uptime=5000 + 12)
        age2 = b.parent_age_seconds(proc_root=d, ppid=2)
        ok("갓 뜬 부모는 12초", age2 is not None and abs(age2 - 12) < 1, str(age2))
        ok("없는 프로세스는 None(못 잼)", b.parent_age_seconds(proc_root=d, ppid=999) is None)
    ok("서버 기동 직후(30초)는 교체가 아니다 → 백업 판단 종전대로", b.worker_respawn_reason(age=30) is None)
    ok("경계 600초는 아직 교체로 보지 않는다", b.worker_respawn_reason(age=600) is None)
    r = b.worker_respawn_reason(age=3600)
    ok("서버가 1시간째인데 일꾼이 떴다 → 교체", bool(r) and "60분" in r, str(r))

    real = b.parent_age_seconds
    try:
        b.parent_age_seconds = lambda *a, **k: None
        ok("못 재면 교체로 보지 않는다(백업이 사라지면 안 된다)", b.worker_respawn_reason() is None)
    finally:
        b.parent_age_seconds = real

    if os.path.exists("/proc/uptime"):
        a = b.parent_age_seconds()
        ok("리눅스에서는 실제 부모 나이를 잰다", a is not None and a >= 0, str(a))


class _Log:
    def __init__(self):
        self.lines = []

    def info(self, m):
        self.lines.append(m)

    warning = error = info


def _wrapper_ns(reason_fn, backup_dir):
    src = read("backend", "main.py")
    fn_src = _func_src(src, "_backup_db_on_startup")
    calls = []
    fake = types.ModuleType("db_backup")
    fake.worker_respawn_reason = reason_fn
    log = _Log()
    ns = {"os": os, "logger": log,
          "_backup_db_on_startup_locked": lambda: calls.append(1)}
    saved = sys.modules.get("db_backup")
    sys.modules["db_backup"] = fake
    old_env = os.environ.get("BACKUP_DIR")
    os.environ["BACKUP_DIR"] = backup_dir
    try:
        exec(fn_src, ns)
        ns["_backup_db_on_startup"]()
    finally:
        if saved is not None:
            sys.modules["db_backup"] = saved
        else:
            sys.modules.pop("db_backup", None)
        if old_env is None:
            os.environ.pop("BACKUP_DIR", None)
        else:
            os.environ["BACKUP_DIR"] = old_env
    return calls, log.lines


def test_wrapper_behaviour():
    src = read("backend", "main.py")
    w = _func_src(src, "_backup_db_on_startup")
    ok("래퍼가 교체 판단을 부른다", "worker_respawn_reason()" in w)
    ok("교체 판단이 잠금보다 먼저다(교체 일꾼은 잠금 파일도 안 건드린다)",
       0 <= w.find("worker_respawn_reason()") < w.find("fcntl.flock(lock_fd"),
       "설명문의 fcntl.flock 이 아니라 실제 잠금 호출과 비교한다")

    with tempfile.TemporaryDirectory() as d:
        calls, lines = _wrapper_ns(lambda: "서버는 60분 전부터 떠 있고 일꾼만 새로 떴다", d)
        ok("교체 일꾼은 백업 본문을 부르지 않는다", calls == [], str(calls))
        ok("…건너뛴 이유를 한 줄 남긴다", any("일꾼 교체 기동" in x for x in lines), str(lines))

        calls, _ = _wrapper_ns(lambda: None, d)
        ok("서버 기동 때는 종전대로 백업 본문을 부른다", calls == [1], str(calls))

        def boom():
            raise RuntimeError("판단 실패")
        calls, _ = _wrapper_ns(boom, d)
        ok("판단이 터져도 종전대로 백업한다", calls == [1], str(calls))


# ==================================================================
# ③ 분석 저장의 상세 HTML 은 옆 표로 — 업체 표에 덩어리를 다시 넣지 않는다
# ==================================================================
def test_no_blob_back_into_clients():
    bad = []
    for name in sorted(os.listdir(BACKEND)):
        if not name.endswith(".py") or name == "detail_html_store.py":
            continue
        with open(os.path.join(BACKEND, name), encoding="utf-8") as f:
            s = f.read()
        for m in re.finditer(r"UPDATE\s+clients\s+SET[^\"']*?detail_html\s*=\s*\?", s, re.I):
            bad.append(f"{name}:{s[:m.start()].count(chr(10)) + 1}")
    ok("업체 표에 상세 HTML 값을 쓰는 곳이 없다(비우기 '' 만 허용)", not bad, ", ".join(bad))

    cd = read("backend", "client_dashboard.py")
    sa = _func_src(cd, "save_analysis")
    hp = _func_src(cd, "_store_detail_html_in_txn")
    ok("분석 저장(/api/cd/analyze)이 옆 표 함수 set_html 을 쓴다(SAVEPOINT 도우미)",
       "_store_detail_html_in_txn(conn, req.client_id, req.detail_html, now)" in sa and "set_html(conn, client_id, html)" in hp)
    ok("…분석과 상세 HTML 을 한 번에 commit 한다(따로 commit 하면 다른 저장이 끼어든다)",
       sa.count("conn.commit()") == 1 and sa.find("_store_detail_html_in_txn(") < sa.find("conn.commit()"))
    ok("…트랜잭션이 통째로 되돌려지면 분석을 다시 쓴다", "not conn.in_transaction" in sa
       and len(re.findall(r"(?<!def )_write_analysis\(\)", sa)) == 2)


def test_set_html_behaviour():
    import detail_html_store as st
    with tempfile.TemporaryDirectory() as d:
        conn = sqlite3.connect(os.path.join(d, "t.db"))
        conn.execute("CREATE TABLE clients (id INTEGER PRIMARY KEY, name TEXT, detail_html TEXT DEFAULT '', "
                     "role TEXT DEFAULT 'advertiser', updated_at TEXT)")
        big = "<div>" + ("상세" * 300000) + "</div>"           # 1MB 안팎
        conn.execute("INSERT INTO clients(id, name, detail_html) VALUES (7, 'x', ?)", (big,))  # 옛 덩어리
        conn.commit()
        st.set_html(conn, 7, big + "<p>새</p>")
        conn.commit()
        left = conn.execute("SELECT length(detail_html) FROM clients WHERE id=7").fetchone()[0]
        ok("저장하면 업체 표의 옛 덩어리도 비운다", left == 0, str(left))
        got = st.get_html(conn, 7)
        ok("옆 표에서 그대로 읽힌다", got.endswith("<p>새</p>") and len(got) > 500000, str(len(got)))
        conn.close()


def test_save_analysis_real():
    """실제 경로(/api/cd/analyze) — 옆 표 쓰기가 트랜잭션 전체를 되돌려도 분석은 남는다(짝 교차검증 지적)."""
    try:
        import asyncio
        import httpx
        from fastapi import FastAPI
    except Exception as e:
        ok("FastAPI · httpx 를 불러올 수 있다(게이트 앞 단계가 설치한다)", False, repr(e))
        return
    tmp = tempfile.mkdtemp(prefix="wrg-save-")
    db = os.path.join(tmp, "t.db")
    os.environ["DB_PATH"] = db
    os.environ.setdefault("REPORTS_DIR", os.path.join(tmp, "reports"))
    os.environ.setdefault("DEFAULT_ADMIN_PASSWORD", "test-only-not-a-secret")
    import auth
    import clients as clmod
    import client_dashboard as cd
    import detail_html_store as st
    cd.DB_PATH = db
    clmod.DB_PATH = db
    clmod.init_clients_db()
    cd.init_client_dashboard_db()
    c = sqlite3.connect(db)
    old = "<div>" + ("옛" * 400000) + "</div>"          # 1MB 안팎 옛 덩어리
    c.execute("INSERT INTO clients (id, name, created_by, role, detail_html) VALUES (7, '시험 업체', 1, 'advertiser', ?)", (old,))
    c.commit()
    c.close()

    app = FastAPI()
    app.include_router(cd.router)
    app.dependency_overrides[auth.get_current_user] = lambda: {"id": 1, "username": "u1", "role": "manager", "name": "시험"}

    async def _post(body):
        tr = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=tr, base_url="http://t") as cl:
            return await cl.post("/api/cd/analyze", json=body)

    def post(body):
        return asyncio.run(_post(body))

    def rows(kw):
        k = sqlite3.connect(db)
        try:
            return k.execute("SELECT COUNT(*) FROM client_analyses WHERE client_id=7 AND keyword=?", (kw,)).fetchone()[0]
        finally:
            k.close()

    def html_now():
        k2 = sqlite3.connect(db)
        try:
            return st.get_html(k2, 7)
        finally:
            k2.close()

    r = post({"client_id": 7, "keyword": "가", "detail_html": "<p>새 상세 HTML</p>" * 50})
    j = r.json()
    ok("평소: 200 · 저장됨 · 상세 HTML 보관됨", r.status_code == 200 and j.get("success") is True
       and j.get("detail_html_saved") is True, str(j)[:200])
    ok("평소: 분석 1행", rows("가") == 1)
    k = sqlite3.connect(db)
    left = k.execute("SELECT length(detail_html) FROM clients WHERE id=7").fetchone()[0]
    got = st.get_html(k, 7)
    ok("평소: 업체 표의 옛 덩어리를 비운다", left == 0, str(left))
    ok("평소: 옆 표에서 새 HTML 이 읽힌다", got.startswith("<p>새 상세 HTML</p>"), got[:40])
    k.close()

    # 분석과 HTML 이 한 트랜잭션인가 — HTML 을 쓰는 순간, 다른 연결에는 그 분석이 아직 안 보여야 한다
    seen = {}
    real_set = st.set_html

    def spy(conn_, cid_, html_):
        seen["in_txn"] = conn_.in_transaction
        o = sqlite3.connect(db)
        try:
            seen["other_sees"] = o.execute("SELECT COUNT(*) FROM client_analyses WHERE client_id=7 AND keyword='라'").fetchone()[0]
        finally:
            o.close()
        return real_set(conn_, cid_, html_)

    st.set_html = spy
    try:
        r = post({"client_id": 7, "keyword": "라", "detail_html": "<p>라 HTML</p>"})
    finally:
        st.set_html = real_set
    ok("한 트랜잭션: HTML 을 쓸 때 분석은 아직 확정 전이다(다른 연결에 0행)",
       seen.get("in_txn") is True and seen.get("other_sees") == 0, str(seen))
    ok("한 트랜잭션: 끝나면 분석 1행 · HTML 도 그 요청 것", r.json().get("detail_html_saved") is True
       and rows("라") == 1 and html_now() == "<p>라 HTML</p>", str(r.json())[:120])

    # 같은 업체 · 키워드 · 날짜를 두 번 저장하면 둘 다 나중 것
    post({"client_id": 7, "keyword": "바", "analysis_data": {"v": "A"}, "detail_html": "<p>A</p>"})
    post({"client_id": 7, "keyword": "바", "analysis_data": {"v": "B"}, "detail_html": "<p>B</p>"})
    k = sqlite3.connect(db)
    ad = k.execute("SELECT analysis_json FROM client_analyses WHERE client_id=7 AND keyword='바'").fetchall()
    k.close()
    ok("같은 날 두 번 저장: 분석 1행 · 내용 B · HTML B", len(ad) == 1 and '"B"' in (ad[0][0] or "")
       and html_now() == "<p>B</p>", f"{ad} {html_now()[:20]}")
    k = sqlite3.connect(db)
    # 옆 표 쓰기가 트랜잭션 전체를 되돌리게 한다(디스크 가득 · 잠금 문제와 같은 모양)
    k.execute("CREATE TRIGGER wrg_ins BEFORE INSERT ON client_detail_html BEGIN SELECT RAISE(ROLLBACK, 'wrg 시험'); END")
    k.execute("CREATE TRIGGER wrg_upd BEFORE UPDATE ON client_detail_html BEGIN SELECT RAISE(ROLLBACK, 'wrg 시험'); END")
    k.commit()
    k.close()
    r = post({"client_id": 7, "keyword": "나", "detail_html": "<p>또 다른 HTML</p>"})
    j = r.json()
    ok("옆 표 실패: 그래도 200 · 저장됨 · 상세 HTML 보관 실패를 알린다", r.status_code == 200 and j.get("success") is True
       and j.get("detail_html_saved") is False, str(j)[:200])
    ok("옆 표 실패: **분석 행은 남는다**(종전 순서였다면 0행)", rows("나") == 1, str(rows("나")))
    k = sqlite3.connect(db)
    ok("옆 표 실패: 앞서 보관한 HTML 은 그대로", st.get_html(k, 7) == "<p>B</p>", st.get_html(k, 7)[:40])
    k.execute("DROP TRIGGER wrg_ins")
    k.execute("DROP TRIGGER wrg_upd")
    # 옛 칸 비우기가 트랜잭션을 통째로 되돌리는 경우(짝 교차검증 2차 — 실패인데 「보관됨」이던 것)
    k.execute("UPDATE clients SET detail_html=? WHERE id=7", ("<div>옛 덩어리</div>",))
    k.execute("CREATE TRIGGER wrg_clear BEFORE UPDATE OF detail_html ON clients BEGIN SELECT RAISE(ROLLBACK, 'wrg 시험'); END")
    k.commit()
    k.close()
    r = post({"client_id": 7, "keyword": "마", "detail_html": "<p>마 HTML</p>"})
    j = r.json()
    ok("옛 칸 비우기 실패: 200 · 저장됨 · 상세 HTML 보관 **실패**로 알린다", r.status_code == 200 and j.get("success") is True
       and j.get("detail_html_saved") is False, str(j)[:200])
    ok("옛 칸 비우기 실패: 분석 행은 남는다", rows("마") == 1, str(rows("마")))
    ok("옛 칸 비우기 실패: 옆 표는 앞서 것 그대로(반쯤 저장되지 않는다)", html_now() == "<p>B</p>", html_now()[:40])
    k = sqlite3.connect(db)
    k.close()
    r = post({"client_id": 7, "keyword": "다"})
    ok("상세 HTML 없이 저장하면 그 칸을 내지 않는다(종전 응답 그대로)", r.status_code == 200
       and "detail_html_saved" not in r.json() and rows("다") == 1, str(r.json())[:200])

    # 옛 칸 비우기가 **그 문장만** 실패(트랜잭션은 살아 있음 · 짝 교차검증 3차) — 옆 표만 새 값이 되면
    # 다음 기동 이관이 옛 덩어리로 새 HTML 을 덮는다. 둘 다 그대로여야 하고 「보관 실패」여야 한다.
    k = sqlite3.connect(db)
    k.execute("DROP TRIGGER wrg_clear")
    k.execute("CREATE TRIGGER wrg_clear_abort BEFORE UPDATE OF detail_html ON clients BEGIN SELECT RAISE(ABORT, 'wrg 시험'); END")
    k.commit()
    k.close()
    r = post({"client_id": 7, "keyword": "사", "detail_html": "<p>사 HTML</p>"})
    j = r.json()
    ok("비우기 문장만 실패: 200 · 저장됨 · 상세 HTML 보관 실패", r.status_code == 200 and j.get("success") is True
       and j.get("detail_html_saved") is False, str(j)[:200])
    ok("비우기 문장만 실패: 분석 1행", rows("사") == 1)
    k = sqlite3.connect(db)
    col = k.execute("SELECT detail_html FROM clients WHERE id=7").fetchone()[0]
    k.close()
    ok("비우기 문장만 실패: 옆 표 · 옛 칸 모두 그대로(새 HTML 만 반쯤 들어가지 않는다)",
       html_now() == "<p>B</p>" and col == "<div>옛 덩어리</div>", f"{html_now()[:20]} / {col[:20]}")
    k = sqlite3.connect(db)
    k.execute("DROP TRIGGER wrg_clear_abort")
    # 통째 되돌림 뒤 다시 쓰기 전에 권한을 다시 본다(짝 교차검증 3차) — 그 사이 가망의 주인이 바뀌면 403
    k.execute("INSERT INTO clients (id, name, created_by, role) VALUES (8, '시험 가망', 1, 'prospect')")
    k.execute("CREATE TRIGGER wrg_ins2 BEFORE INSERT ON client_detail_html BEGIN SELECT RAISE(ROLLBACK, 'wrg 시험'); END")
    k.execute("CREATE TRIGGER wrg_upd2 BEFORE UPDATE ON client_detail_html BEGIN SELECT RAISE(ROLLBACK, 'wrg 시험'); END")
    k.commit()
    k.close()
    real_store = cd._store_detail_html_in_txn

    def store_then_owner_changes(conn_, cid_, html_, now_):
        res = real_store(conn_, cid_, html_, now_)      # 옆 표가 트랜잭션을 통째로 되돌린다
        o = sqlite3.connect(db)
        o.execute("UPDATE clients SET created_by=2 WHERE id=8")   # 그 사이 다른 저장이 주인을 바꿨다
        o.commit()
        o.close()
        return res

    cd._store_detail_html_in_txn = store_then_owner_changes
    try:
        r = post({"client_id": 8, "keyword": "아", "detail_html": "<p>아</p>"})
    finally:
        cd._store_detail_html_in_txn = real_store
    k = sqlite3.connect(db)
    n8 = k.execute("SELECT COUNT(*) FROM client_analyses WHERE client_id=8").fetchone()[0]
    k.close()
    ok("통째 되돌림 뒤 주인이 바뀌면 다시 쓰지 않고 403", r.status_code == 403 and n8 == 0, f"{r.status_code} · 분석 {n8}행")

    # ⑤ 빠른 업체 등록(/api/cd/quick-register) — 같은 SAVEPOINT 도우미(짝 교차검증에서 찾은 선행 결함 · 대표 「고치자」)
    async def _qr(body):
        tr = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=tr, base_url="http://t") as cl:
            return await cl.post("/api/cd/quick-register", json=body)

    def qr(body):
        return asyncio.run(_qr(body))

    def client_of(name):
        k2 = sqlite3.connect(db)
        try:
            r_ = k2.execute("SELECT id FROM clients WHERE name=?", (name,)).fetchall()
            return [x[0] for x in r_]
        finally:
            k2.close()

    def analyses_of(cid):
        k2 = sqlite3.connect(db)
        try:
            return k2.execute("SELECT COUNT(*) FROM client_analyses WHERE client_id=?", (cid,)).fetchone()[0]
        finally:
            k2.close()

    # 옆 표가 트랜잭션을 통째로 되돌리는 상태(wrg_ins2 · wrg_upd2 가 아직 걸려 있다)
    r = qr({"name": "빠른등록 시험 하나", "keyword": "자", "detail_html": "<p>q1</p>"})
    ok("빠른 등록 · 통째 되돌림: 「등록됨」이라 하지 않고 오류(500) · 업체 0곳",
       r.status_code == 500 and client_of("빠른등록 시험 하나") == [], f"{r.status_code} {str(r.json())[:120]}")
    k = sqlite3.connect(db)
    k.execute("DROP TRIGGER wrg_ins2")
    k.execute("DROP TRIGGER wrg_upd2")
    k.execute("CREATE TRIGGER wrg_ins_abort BEFORE INSERT ON client_detail_html BEGIN SELECT RAISE(ABORT, 'wrg 시험'); END")
    k.commit()
    k.close()
    r = qr({"name": "빠른등록 시험 둘", "keyword": "차", "detail_html": "<p>q2</p>"})
    j = r.json()
    ids = client_of("빠른등록 시험 둘")
    ok("빠른 등록 · HTML 만 실패: 200 · 업체 · 분석은 등록 · detail_html_saved=false",
       r.status_code == 200 and j.get("success") is True and j.get("detail_html_saved") is False
       and len(ids) == 1 and j.get("client_id") == ids[0] and analyses_of(ids[0]) == 1, str(j)[:200])
    k = sqlite3.connect(db)
    k.execute("DROP TRIGGER wrg_ins_abort")
    k.commit()
    k.close()
    r = qr({"name": "빠른등록 시험 셋", "keyword": "카", "detail_html": "<p>q3</p>"})
    j = r.json()
    k = sqlite3.connect(db)
    got3 = st.get_html(k, j.get("client_id") or -1)
    k.close()
    ok("빠른 등록 · 평소: 200 · 상세 HTML 보관됨 · 옆 표에서 읽힘", r.status_code == 200
       and j.get("detail_html_saved") is True and got3 == "<p>q3</p>", str(j)[:160])
    r = qr({"name": "빠른등록 시험 넷", "keyword": "타"})
    ok("빠른 등록 · 상세 HTML 없이: 종전 응답 그대로(그 칸 없음)", r.status_code == 200
       and "detail_html_saved" not in r.json() and len(client_of("빠른등록 시험 넷")) == 1, str(r.json())[:160])


def test_set_html_atomic():
    """set_html — 옆 표 쓰기와 옛 칸 비우기는 둘 다 되거나 둘 다 안 된다(짝 교차검증 3차)."""
    import detail_html_store as st
    with tempfile.TemporaryDirectory() as d:
        c = sqlite3.connect(os.path.join(d, "a.db"))
        c.execute("CREATE TABLE clients (id INTEGER PRIMARY KEY, name TEXT, detail_html TEXT DEFAULT '')")
        c.execute("INSERT INTO clients VALUES (9, 'x', '')")
        c.commit()
        st.set_html(c, 9, "<p>앞</p>")
        c.commit()
        c.execute("UPDATE clients SET detail_html='<div>옛</div>' WHERE id=9")
        c.execute("CREATE TRIGGER t_abort BEFORE UPDATE OF detail_html ON clients BEGIN SELECT RAISE(ABORT, 'x'); END")
        c.commit()
        raised = False
        try:
            st.set_html(c, 9, "<p>새</p>")
        except Exception:
            raised = True
        c.commit()
        ok("비우기가 실패하면 set_html 이 실패를 올린다(삼키지 않는다)", raised)
        ok("…옆 표는 앞 값 그대로", st.get_html(c, 9) == "<p>앞</p>", st.get_html(c, 9))
        ok("…옛 칸도 그대로", c.execute("SELECT detail_html FROM clients WHERE id=9").fetchone()[0] == "<div>옛</div>")
        c.execute("DROP TRIGGER t_abort")
        c.commit()
        st.set_html(c, 9, "<p>새</p>")
        ok("트랜잭션은 호출부가 닫는다(set_html 은 commit 하지 않는다)", c.in_transaction)
        c.commit()
        ok("정상이면 옆 표 새 값 · 옛 칸 비움", st.get_html(c, 9) == "<p>새</p>"
           and c.execute("SELECT detail_html FROM clients WHERE id=9").fetchone()[0] == "")
        c.close()


def test_purge_side_table():
    """업체를 지우면 상세 HTML 옆 표도 지운다(짝 교차검증 2차 — 지운 업체의 HTML 이 남았다)."""
    import client_purge as cp
    import detail_html_store as st
    ok("삭제 자식 표 목록에 상세 HTML 옆 표가 있다", ("client_detail_html", "client_id") in cp.CHILD_TABLES)
    with tempfile.TemporaryDirectory() as d:
        c = sqlite3.connect(os.path.join(d, "p.db"))
        c.execute("CREATE TABLE clients (id INTEGER PRIMARY KEY, name TEXT, detail_html TEXT DEFAULT '')")
        c.execute("INSERT INTO clients VALUES (3, 'x', ''), (4, 'y', '')")
        st.set_html(c, 3, "<p>3</p>")
        st.set_html(c, 4, "<p>4</p>")
        c.commit()
        removed = cp.purge_client_children(c, 3)
        c.execute("DELETE FROM clients WHERE id=3")
        c.commit()
        ok("지운 업체의 HTML 은 없어진다", c.execute("SELECT COUNT(*) FROM client_detail_html WHERE client_id=3").fetchone()[0] == 0,
           str(removed))
        ok("다른 업체 HTML 은 그대로", st.get_html(c, 4) == "<p>4</p>")
        c.close()


class _Rows:
    def __init__(self, rows):
        self._rows = rows

    def fetchall(self):
        return list(self._rows)

    def fetchone(self):
        return self._rows[0] if self._rows else None


def test_migrate_race():
    """기동 이관이 옛 값을 읽은 뒤 분석 저장이 끼어들어도, 이관이 새 HTML 을 옛 값으로 덮지 않는다."""
    import detail_html_store as st
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "m.db")
        c = sqlite3.connect(path, timeout=5)
        c.execute("CREATE TABLE clients (id INTEGER PRIMARY KEY, name TEXT, detail_html TEXT DEFAULT '')")
        c.execute("INSERT INTO clients VALUES (5, 'x', '<p>옛 값</p>'), (6, 'y', '<p>6 옛 값</p>')")
        c.commit()
        other = sqlite3.connect(path, timeout=5)
        fired = {"n": 0}

        class Proxy:
            def __init__(self, conn):
                self.c = conn

            def execute(self, sql, *a):
                cur = self.c.execute(sql, *a)
                if "!= ''" in sql and "LIMIT" in sql and not fired["n"]:
                    rows = cur.fetchall()
                    fired["n"] = 1
                    st.set_html(other, 5, "<p>새 값</p>")     # 그 사이 분석 저장(다른 연결 · 확정)
                    other.commit()
                    return _Rows(rows)
                return cur

            def commit(self):
                self.c.commit()

            def rollback(self):
                self.c.rollback()

            @property
            def in_transaction(self):
                return self.c.in_transaction

        n = st.migrate_batch(Proxy(c), limit=10)
        ok("끼어든 저장이 있어도 이관이 끝까지 돈다(처리 2곳)", n == 2, str(n))
        ok("끼어든 새 HTML 을 옛 값으로 덮지 않는다", st.get_html(c, 5) == "<p>새 값</p>", st.get_html(c, 5))
        ok("끼어들지 않은 업체는 그대로 옮긴다", st.get_html(c, 6) == "<p>6 옛 값</p>")
        ok("옛 칸은 모두 비었다", c.execute("SELECT COUNT(*) FROM clients WHERE detail_html != ''").fetchone()[0] == 0)
        ok("다시 돌리면 0(끝)", st.migrate_batch(c, limit=10) == 0)
        other.close()
        c.close()


# ==================================================================
# ④ 배포 게이트에 등록돼 있는가
# ==================================================================
def test_gate_registered():
    y = read(".github", "workflows", "deploy.yml")
    ok("deploy.yml 이 이 시험을 부른다", "test_worker_restart_guard.py" in y)
    i = y.find("test_worker_restart_guard.py")
    ok("…그 단계가 uvicorn 0.30.6 을 설치한다", "uvicorn==0.30.6" in y[max(0, i - 400):i])


if __name__ == "__main__":
    print("① 일꾼 생존 확인 30초")
    test_pin_and_wiring()
    test_patch_default()
    test_real_server_freeze()
    print("② 일꾼 교체 기동이면 시작 시 백업 생략")
    test_respawn_rule()
    test_wrapper_behaviour()
    print("③ 분석 저장의 상세 HTML 은 옆 표로")
    test_no_blob_back_into_clients()
    test_set_html_behaviour()
    test_save_analysis_real()
    test_set_html_atomic()
    test_purge_side_table()
    test_migrate_race()
    print("④ 게이트 등록")
    test_gate_registered()
    print(f"\n통과 {_pass} · 실패 {_fail}")
    sys.exit(1 if _fail else 0)
