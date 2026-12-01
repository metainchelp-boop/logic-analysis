"""서버 실행기 — uvicorn 일꾼 생존 확인을 5초 → 30초로 (2026-12-01 대표 「원인 고쳐」).

⚠️ **왜 — 일꾼이 죽는 장치를 원본 코드로 확인했다**
   uvicorn 0.30.6 은 0.5초마다 일꾼마다 "ping" 을 보내고 **5초 안에 "pong" 이 없으면 그 일꾼을
   죽이고(SIGKILL) 새로 띄운다**(uvicorn/supervisors/multiprocess.py `Process.ping(timeout=5)` ·
   `keep_subprocess_alive`). 그 일꾼이 처리 중이던 요청은 모두 끊긴다(직원 화면 502).
   운영 기록(11/29~11/30 · 읽기 전용 진단): 일꾼 교체 7회 · 충돌(Fatal Python error) 0 ·
   메모리 부족 종료 0 · 컨테이너 재시작 0 — 그래서 이 5초 확인에 걸린 것으로 본다(추정 · 일꾼이 스스로 끝나도
   uvicorn 은 같은 「Child process … died」 줄을 남겨, 진단만으로는 둘을 가르지 못했다).
   4GB 서버에 DB 2.7GB · 스왑 사용 중이라 디스크가 바쁜 몇 초 동안 일꾼이 늦게 답할 수 있다(추정).
   그 몇 초 때문에 처리 중인 요청까지 버리는 것은 손해가 더 크다.

⭐ 30초 = gunicorn 의 기본 일꾼 시간 제한과 같은 값. nginx 기본 응답 대기(60초)보다 짧다(서버 nginx 설정값은 확인하지 않음).
   정말로 멈춘 일꾼(30초 넘게 무응답)은 지금처럼 바꿔 띄운다.

⚠️ uvicorn 0.30.6 에는 이 시간을 바꾸는 설정이 없다(뒤 판에는 `--timeout-worker-healthcheck` 가 있다 —
   0.49 판에서 확인 · 몇 판부터인지는 확인하지 않음). 판을 크게 올리는 것은 위험이 더 커서 **고정된 판(0.30.6)의
   `Process.is_alive` 기본값만** 바꾼다. 판이 바뀌면 이 파일은 손대지 않고 그대로 uvicorn 을 띄운다
   (경고 한 줄) — 회귀 시험(test_worker_healthcheck.py)이 판 고정을 지킨다.

쓰는 법(backend/Dockerfile CMD):
    python serve.py main:app --host 0.0.0.0 --port 5050 --workers 5
   인자는 uvicorn 명령과 똑같다(그대로 uvicorn.main 에 넘긴다).
"""
import inspect
import logging
import sys

import uvicorn
from uvicorn.supervisors import multiprocess as _mp

logger = logging.getLogger("uvicorn.error")

EXPECTED_UVICORN = "0.30.6"
WORKER_HEALTHCHECK_TIMEOUT = 30.0


def patch_worker_healthcheck(timeout=WORKER_HEALTHCHECK_TIMEOUT):
    """일꾼 생존 확인 기본 시간을 바꾼다. 바꿨으면 True.

    판이 다르거나 함수 모양이 다르면 손대지 않는다(False) — 모르는 내부를 고치지 않는다.
    """
    if getattr(uvicorn, "__version__", "") != EXPECTED_UVICORN:
        logger.warning(f"[serve] uvicorn {getattr(uvicorn, '__version__', '?')} — "
                       f"{EXPECTED_UVICORN} 이 아니라 일꾼 생존 확인 시간을 바꾸지 않는다(uvicorn 기본값 그대로)")
        return False
    proc = getattr(_mp, "Process", None)
    orig = getattr(proc, "is_alive", None)
    if proc is None or orig is None:
        return False
    if getattr(orig, "_healthcheck_patched", False):
        return True
    try:
        params = inspect.signature(orig).parameters
    except (TypeError, ValueError):
        return False
    if "timeout" not in params:
        return False

    def is_alive(self, timeout: float = timeout) -> bool:
        return orig(self, timeout)

    is_alive._healthcheck_patched = True
    is_alive.__doc__ = f"일꾼 생존 확인 — 기본 {timeout:g}초(serve.py)"
    proc.is_alive = is_alive
    return True


def main(argv=None):
    patched = patch_worker_healthcheck()
    # 로깅 설정은 uvicorn.main 안에서 된다 — 그 전이라 print 로 남긴다(배포 뒤 확인 표지).
    print(f"[serve] 일꾼 생존 확인 {WORKER_HEALTHCHECK_TIMEOUT:g}초" if patched
          else "[serve] 일꾼 생존 확인 시간을 바꾸지 않음(판이 달라 uvicorn 기본값 그대로)", file=sys.stderr, flush=True)
    return uvicorn.main(args=argv)


if __name__ == "__main__":
    sys.exit(main())
