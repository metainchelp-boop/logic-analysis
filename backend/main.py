"""
로직 분석 프로그램 v3 - 백엔드 API 서버
FastAPI 기반 - 에이전시 버전 (로그인/권한/광고주관리/보고서)
"""
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException, BackgroundTasks, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.middleware.gzip import GZipMiddleware
from pydantic import BaseModel, field_validator
from typing import Optional, List, Dict, Any
from datetime import datetime, date
import os
import re          # ⚠️ 전역에 없어서 Pydantic 검증기(전화번호·리포트 시각)가
                   #    매번 NameError → 500 이었다(2026-09-10 실측). 함수 안에서만
                   #    import 하던 탓에 클래스 본문의 검증기는 그 이름을 못 봤다.
import time
import logging
import faulthandler

# 네이티브 크래시(SIGSEGV/SIGABRT 등) 발생 시 파이썬 스택을 stderr에 덤프한다.
# 워커가 커널 로그(dmesg)에 안 찍히는 방식으로 죽을 때 정확한 크래시 위치를
# docker logs에서 확인하기 위함. (동작 변화 없음, 진단 전용)
faulthandler.enable()

# 타임존 설정 (Docker 컨테이너 UTC 대응 — KST 강제)
os.environ.setdefault('TZ', 'Asia/Seoul')
try:
    time.tzset()
except AttributeError:
    pass  # Windows에서는 tzset 미지원

# v3 신규 모듈 임포트
from fastapi import Depends
from auth import router as auth_router, init_auth_db, get_current_user, require_role, UserRole
from clients import router as clients_router, init_clients_db
from reports import router as reports_router, init_reports_db
from client_dashboard import router as cd_router, init_client_dashboard_db
from chat import router as chat_router, init_chat_db
from seo_generate import router as seo_generate_router, init_seo_db
from collector import router as collector_router, init_collector_db
import rank_link
from rank_link import init_rank_link_db
from datalab import (CATEGORY_MAP, analyze_datalab, datalab_quota_exhausted, get_proposal_search_months,
                     get_proposal_search_trend, get_proposal_shopping_buyers)
from shopping_market import read_shopping_market

logger = logging.getLogger(__name__)

# API 키 인증 (빈 문자열이면 명시적 DEV_MODE 필요)
API_KEY = os.getenv("API_KEY", "")
_DEV_MODE = os.getenv("DEV_MODE", "").lower() in ("1", "true", "yes")
# 인증 면제 경로
AUTH_EXEMPT_PATHS = [
    "/api/health", "/docs", "/openapi.json", "/redoc", "/api/auth/login",
    "/api/reports/view/", "/api/internal/handovers/",
]


class ApiKeyAuthMiddleware(BaseHTTPMiddleware):
    """API 키 기반 인증 미들웨어"""
    async def dispatch(self, request: Request, call_next):
        # 인증 면제 경로 확인
        if any(request.url.path.startswith(p) for p in AUTH_EXEMPT_PATHS):
            return await call_next(request)
        # OPTIONS (CORS preflight)는 통과
        if request.method == "OPTIONS":
            return await call_next(request)
        # API 키 미설정 → JWT 인증에 위임 (라우트 레벨에서 get_current_user가 보호)
        if not API_KEY:
            return await call_next(request)
        # API 키 검증
        provided_key = request.headers.get("X-API-Key", "")
        if provided_key != API_KEY:
            return JSONResponse(
                status_code=401,
                content={"success": False, "error": "인증 실패: 유효한 API 키가 필요합니다."}
            )
        return await call_next(request)

from database import (
    DB_PATH,
    init_db, add_tracked_product, get_all_tracked_products,
    delete_tracked_product, add_tracked_keyword, KeywordLimitError, get_keywords_for_product,
    get_keyword_product_and_count, delete_tracked_keyword,
    save_ranking, get_ranking_history, save_competitor_snapshot,
    get_notification_settings, update_notification_settings
)
from keyword_limit import MAX_MANUAL_KEYWORDS
from handover_transfer import HandoverTransferService
from handover_transfer_api import create_handover_router
from naver_crawler import (
    find_product_rank, get_product_info,
    generate_rank_analysis, extract_product_id_from_url,
    extract_store_name_from_url, search_products,
    get_keyword_volume
)
from scheduler import start_scheduler, stop_scheduler, reschedule_report
from kakao_notify import is_configured as is_solapi_configured
import place_crawler  # 플레이스(지역 검색) 업종 어댑터 — vertical="place" 분기에서만 사용

def _verify_db_integrity():
    """앱 시작 시 DB 경로 및 데이터 무결성 검증.
    볼륨 마운트 미스매치로 인한 데이터 손실을 조기에 감지한다."""
    import sqlite3
    db_path = os.getenv("DB_PATH", "/app/data/logic_data.db")
    db_dir = os.path.dirname(os.path.abspath(db_path))

    logger.info(f"📂 DB 경로: {os.path.abspath(db_path)}")
    logger.info(f"📂 DB 디렉토리: {db_dir}")

    # 1) DB 디렉토리가 볼륨 마운트인지 확인 (/app/data 여야 함)
    if not os.path.isdir(db_dir):
        logger.error(f"❌ DB 디렉토리가 존재하지 않습니다: {db_dir}")
        logger.error("   → Docker 볼륨 마운트를 확인하세요: -v /root/logic-analysis-deploy/data:/app/data")
        return

    # 2) DB 파일 존재 여부
    if not os.path.exists(db_path):
        logger.warning(f"⚠️ DB 파일이 없습니다 (신규 생성 예정): {db_path}")
        return

    # 3) DB 파일 크기 확인 (빈 DB 감지)
    db_size = os.path.getsize(db_path)
    logger.info(f"📊 DB 파일 크기: {db_size:,} bytes")
    if db_size < 4096:
        logger.warning(f"⚠️ DB 파일이 비정상적으로 작습니다 ({db_size} bytes). 데이터 손실 가능성!")

    # 4) 핵심 테이블 데이터 수 확인
    try:
        conn = sqlite3.connect(db_path, timeout=10)
        conn.row_factory = sqlite3.Row

        tables_to_check = {
            'clients': '업체(광고주)',
            'users': '사용자',
            'tracked_products': '추적 상품',
            'client_analyses': '업체 분석 이력',
        }

        for table, label in tables_to_check.items():
            try:
                row = conn.execute(f"SELECT COUNT(*) as cnt FROM {table}").fetchone()
                count = row['cnt'] if row else 0
                if count == 0 and table == 'clients':
                    logger.warning(f"⚠️ {label} 테이블이 비어있습니다! (이전 데이터 손실 가능성)")
                else:
                    logger.info(f"  ✅ {label}: {count}건")
            except Exception:
                logger.info(f"  ℹ️ {label} 테이블 미존재 (초기화 예정)")

        conn.close()
    except Exception as e:
        logger.error(f"❌ DB 무결성 검증 실패: {e}")


def _backup_db_on_startup():
    """앱 시작 시 DB 백업 — **워커 간 잠금 래퍼.** 실제 작업은 아래 `_backup_db_on_startup_locked`.

    ⚠️ **왜 잠금이 필요한가 (2026-09-14 실측으로 확정)**
       이 앱은 `gunicorn -w 3` 으로 뜬다(Dockerfile). FastAPI lifespan 은 **워커마다**
       돌기 때문에 이 함수도 **3번** 실행된다. 그런데 백업 파일 이름은 `초` 단위 시각이라
       세 워커가 **같은 파일 이름**을 잡고 동시에 쓴다.

       배포 #437 기동 로그가 그 장면이다(UTC):
         06:34:31  ℹ️ 최근(0분 전) 백업 존재 — 시작 시 백업 생략   ← 세 줄(워커 3개)
         06:34:59  ✅ DB 백업 완료: …_20260914_153431.db
         06:37:46  ✅ DB 백업 완료: …_20260914_153431.db          ← **같은 파일에 두 번**
         06:38:57  ❌ 압축본이 복구에 쓸 수 없다 — Error -3 … invalid stored block lengths
         06:40:14  ❌ 압축본이 복구에 쓸 수 없다 — FileNotFoundError: …db.gz
       ⇒ 둘이 같은 `.gz` 에 겹쳐 써서 깨졌고(-3), 한쪽이 깨진 것을 지우자 다른 쪽은
         그 파일을 못 찾았다(FileNotFoundError). **압축이 실패해 비압축 2.7GB 가 남는다.**

    ⚠️ **왜 `fcntl.flock` 인가** — 잠금 파일을 만들었다 지우는 방식은 프로세스가 죽으면
       파일이 남아 **다음 기동부터 영영 백업이 안 도는** 더 나쁜 고장이 된다.
       `flock` 은 프로세스가 죽으면 커널이 알아서 푼다.
    ⚠️ **잠금을 못 걸면 건너뛴다(백업을 두 번 하지 않는다).** 단 `fcntl` 자체를 못 쓰는
       환경에서는 **종전 동작 그대로** 진행한다 — 잠금 때문에 백업이 사라지면 안 된다.
    ⭐ 스케줄러(00:30)는 이미 워커 잠금이 있어 이 사고와 무관하다 — **경로가 둘인 것을 또 놓쳤다.**

    ⚠️ **일꾼 교체 기동이면 하지 않는다 (2026-12-01 · 운영 기록의 시각 순서)**
       uvicorn 이 늦은 일꾼 하나를 바꿔 띄우면 그 일꾼도 여기를 지난다. 6시간 안 백업이 없으면
       2.7GB 복사 · 압축 · 검증이 돌고, 그 뒤 다른 일꾼이 **또 죽었다**(11/29 16:20 → 16:21 ·
       11/30 11:29:17 → 11:29:52 · 읽기 · 쓰기에 멈춘 것으로 본 추정). 서버를 새로 띄울 때만 백업한다.
       판단 규칙 · 못 재면 종전대로 = db_backup.worker_respawn_reason.
    """
    try:
        from db_backup import worker_respawn_reason
        _respawn = worker_respawn_reason()
    except Exception:
        _respawn = None                             # 판단을 못 하면 종전대로(백업이 사라지면 안 된다)
    if _respawn:
        logger.info(f"ℹ️ 일꾼 교체 기동 — 시작 시 백업 생략({_respawn} · 백업은 서버 기동 때와 00:30)")
        return

    backup_dir = os.getenv("BACKUP_DIR", "/app/data/backups")
    try:
        import fcntl
    except Exception:
        return _backup_db_on_startup_locked()      # 잠금을 못 쓰는 환경 — 종전대로

    lock_fd = None
    try:
        os.makedirs(backup_dir, exist_ok=True)
        lock_fd = os.open(os.path.join(backup_dir, ".startup_backup.lock"),
                          os.O_CREAT | os.O_RDWR, 0o644)
        fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except (OSError, IOError, BlockingIOError):
        # 다른 워커가 이미 하고 있다 — 조용히 건너뛴다(백업은 한 번이면 된다).
        if lock_fd is not None:
            try:
                os.close(lock_fd)
            except Exception:
                pass
        logger.info("ℹ️ 다른 워커가 시작 시 백업을 진행 중 — 이 워커는 건너뜁니다")
        return
    try:
        return _backup_db_on_startup_locked()
    finally:
        try:
            fcntl.flock(lock_fd, fcntl.LOCK_UN)
        except Exception:
            pass
        try:
            os.close(lock_fd)
        except Exception:
            pass


def _backup_db_on_startup_locked():
    """앱 시작 시 DB 자동 백업 (데이터가 있는 경우에만)

    ⚠️ 이 함수는 **위 래퍼를 통해서만** 부른다 — 직접 부르면 워커 잠금이 빠진다.
       본문은 2026-09-14 에 한 글자도 고치지 않았다(잠금만 바깥에 씌웠다).
    """
    import sqlite3
    import shutil
    db_path = os.getenv("DB_PATH", "/app/data/logic_data.db")

    if not os.path.exists(db_path) or os.path.getsize(db_path) < 4096:
        return

    # clients 테이블에 데이터가 있을 때만 백업
    try:
        conn = sqlite3.connect(db_path, timeout=10)
        row = conn.execute("SELECT COUNT(*) as cnt FROM clients").fetchone()
        client_count = row[0] if row else 0
        conn.close()

        if client_count == 0:
            logger.info("ℹ️ 업체 데이터 없음 — 시작 시 백업 건너뜀")
            return
    except Exception:
        return

    backup_dir = os.path.join(os.path.dirname(os.path.abspath(db_path)), "backups")
    os.makedirs(backup_dir, exist_ok=True)

    # 보관 개수 — scheduler.BACKUP_KEEP 과 동일하게 2개.
    # ⚠️ 종전 5개는 DB 1.2GB 시절 산정치(1.2×5≈6GB)인데 DB 가 4.8GB 로 커져
    #    5개=24GB → 36GB 디스크를 혼자 채우는 값이 돼 있었다. 크기가 커졌으면
    #    세대 수도 같이 내려야 한다(2026-08-05 디스크 89% 재발로 확인).
    MAX_BACKUPS = 2

    def _list_backups():
        """세대 정리 대상 — 압축(.db.gz)·비압축(.db) 모두 포함.
        ⚠️ 종전엔 .db 만 세어 스케줄러가 만든 .db.gz 가 프루너에 안 잡혔다
           (두 백업 경로가 서로의 파일을 못 보고 각자 쌓임)."""
        return sorted(
            f for f in os.listdir(backup_dir)
            if f.startswith("logic_analysis_backup_") and (f.endswith(".db") or f.endswith(".db.gz"))
        )

    def _prune(keep):
        """최신 keep **세대**만 남긴다(한 세대의 .db·.db.gz 는 함께 처리).

        ⚠️ 2026-09-11 수정 — 종전엔 **파일 개수**를 셌다. 압축이 끊겨 비압축 원본이
           남은 날에는 그 하루가 파일 2개를 차지해, keep=1 이면 **지난 세대가 통째로
           밀려났다.** 그날 실측: 부팅 백업이 00:30 세대의 비압축본을 지웠고 그것이
           **그 시점 유일하게 복구 가능한 백업**이었다(자기가 만든 것이 정상이라 무해했을 뿐).
           판단 규칙은 db_backup.plan_prune 에 있고 회귀 시험이 지킨다.
        """
        try:
            from db_backup import plan_prune
        except Exception as _ie:   # 규칙을 못 읽으면 지우지 않는다(백업을 잃는 쪽으로 실패하지 않는다)
            logger.warning(f"백업 정리 규칙 로드 실패 — 이번 정리 건너뜀: {_ie}")
            return
        try:
            for _f in plan_prune(os.listdir(backup_dir), keep):
                os.remove(os.path.join(backup_dir, _f))
                logger.info(f"  🗑️ 오래된 백업 삭제: {_f}")
        except Exception as _pe:
            logger.warning(f"백업 정리 실패(무시): {_pe}")

    # 1) 잦은 재시작 시 백업 폭증 방지: 최근 6시간 내 백업이 있으면 새 백업 생략(개수 정리만)
    try:
        _existing = _list_backups()
        if _existing:
            _latest = os.path.join(backup_dir, _existing[-1])
            _age = time.time() - os.path.getmtime(_latest)
            if _age < 6 * 3600:
                logger.info(f"ℹ️ 최근({int(_age/60)}분 전) 백업 존재 — 시작 시 백업 생략")
                _prune(MAX_BACKUPS)
                return
    except Exception:
        pass

    # 2) (2026-09-22 코덱스 이식) 새 일관 백업이 **생기기 전에는** 이전 복구 세대를 지우지 않는다.
    #    종전엔 여기서 먼저 지워 공간을 확보했는데, 그 뒤 백업이 실패하면 복구 가능한 세대가 하나 줄어 있었다.
    #    공간이 모자라면 아래 3) 디스크 가드가 백업을 생략한다(세대는 그대로).

    # 3) 디스크 여유 가드: 여유 < DB크기×1.5면 백업 생략(디스크 풀로 앱 마비 방지)
    try:
        _db_size = os.path.getsize(db_path)
        _free = shutil.disk_usage(backup_dir).free
        if _free < _db_size * 1.5:
            logger.error(
                f"⚠️ 디스크 여유 부족(여유 {_free//(1024**2)}MB < 필요 {int(_db_size*1.5)//(1024**2)}MB) "
                f"— 백업 생략. 디스크 정리가 필요합니다!"
            )
            return
    except Exception:
        pass

    # 4) 백업 생성
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_path = os.path.join(backup_dir, f"logic_analysis_backup_{ts}.db")

    def _compress(raw_path):
        """비압축 .db → .db.gz 로 압축하고, **끝까지 풀리는지 확인한 뒤에만** 원본을 지운다.

        ⚠️ 2026-09-11 수정 — 종전엔 압축 직후 원본을 지웠고 **압축본이 쓸 수 있는지
           아무도 안 봤다.** 9/11 00:30 백업이 9.0%(243MB/2.7GB)에서 끊겼는데 로그는
           「완료」만 찍었다(배포가 컨테이너를 교체하며 gzip 을 죽였다).
           스케줄 백업(scheduler._run_daily_db_backup)은 그날 고쳤는데 **이 경로가 빠져
           있었다** — 백업 경로가 둘인 것을 놓쳤다.
        ⭐ 「백업을 만들었다」와 「그 백업으로 되돌릴 수 있다」는 다른 축이다.
        """
        import gzip
        gz_path = raw_path + ".gz"
        try:
            _raw_size = os.path.getsize(raw_path)
        except Exception:
            _raw_size = None
        try:
            with open(raw_path, "rb") as f_in, gzip.open(gz_path, "wb", compresslevel=6) as f_out:
                shutil.copyfileobj(f_in, f_out, length=1024 * 1024)

            from db_backup import verify_gzip
            _ok, _n, _why = verify_gzip(gz_path, expect_bytes=_raw_size)
            if not _ok:
                # 깨진 압축본은 버리고 **비압축 원본을 그날의 백업으로 남긴다.**
                logger.error(f"❌ 백업 압축본이 복구에 쓸 수 없다 — {_why}")
                logger.error("   압축본을 버리고 비압축 원본을 백업으로 남긴다.")
                try:
                    os.remove(gz_path)
                except Exception:
                    pass
                return
            _sz = os.path.getsize(gz_path) // (1024 ** 2)
            logger.info(f"  🔎 백업 압축 검증 통과 — 푼 크기 {_n:,} bytes = 원본과 일치")
            os.remove(raw_path)
            logger.info(f"  🗜️ 백업 압축 완료: {os.path.basename(gz_path)} ({_sz}MB)")
        except Exception as _ce:
            try:
                if os.path.exists(gz_path):
                    os.remove(gz_path)
            except Exception:
                pass
            logger.warning(f"백업 압축 실패(비압축 원본 유지): {_ce}")

    try:
        # SQLite online backup API 사용 (WAL 안전)
        from contextlib import closing
        with closing(sqlite3.connect(db_path)) as src, closing(sqlite3.connect(backup_path)) as dst:
            src.backup(dst)
        logger.info(f"✅ DB 백업 완료: {backup_path} (업체 {client_count}건)")
        _compress(backup_path)
    except Exception as e:
        # (2026-09-22 코덱스 이식) .db 파일 단독 복사 폴백을 **뺐다** — WAL 에 남은 커밋이 빠진 사본이 「백업 완료」로
        #    승격되던 구멍. 실패한 백업은 지우고 이전 세대를 그대로 둔다(그래서 위 2) 에서 미리 안 지운다).
        try:
            if os.path.exists(backup_path):
                os.remove(backup_path)
        except Exception:
            pass
        logger.error(f"❌ DB 일관 백업 실패 — 이전 백업 보존: {e}")
        return

    # 5) 최종 보관 개수 정리
    _prune(MAX_BACKUPS)


@asynccontextmanager
async def lifespan(app):
    # Startup
    missing = []
    if not os.getenv("NAVER_CLIENT_ID"):
        missing.append("NAVER_CLIENT_ID")
    if not os.getenv("NAVER_CLIENT_SECRET"):
        missing.append("NAVER_CLIENT_SECRET")
    if missing:
        logger.warning(f"⚠️ 필수 환경변수 미설정: {', '.join(missing)} — 순위 조회 기능이 동작하지 않습니다.")
    if not API_KEY:
        logger.warning("⚠️ API_KEY 미설정 — API 키 미들웨어 비활성화 (JWT 인증은 라우트 레벨에서 동작)")

    # DB 무결성 검증 (테이블 초기화 전)
    _verify_db_integrity()

    init_db()
    init_auth_db()
    init_clients_db()
    init_reports_db()
    init_client_dashboard_db()
    init_chat_db()
    init_seo_db()
    init_collector_db()   # 수집기 테이블(collected_serp)
    init_rank_link_db()   # 순위 두 축 브리지(rank_link) — 읽기 경로 무변경
    handover_transfer_service.initialize()

    # DB 무결성 검증 후 백업 (테이블 초기화 이후)
    _backup_db_on_startup()

    start_scheduler()
    yield
    # Shutdown
    stop_scheduler()

app = FastAPI(
    title="로직 분석 프로그램 v3",
    description="네이버 쇼핑 키워드 분석 + 상품 노출 순위 추적",
    version="3.0.0",
    lifespan=lifespan,
)

# CORS 설정 - 허용 도메인 제한
ALLOWED_ORIGINS = os.getenv("ALLOWED_ORIGINS", "https://logic.metainc.co.kr").split(",")
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE"],
    allow_headers=["Content-Type", "Authorization", "X-API-Key", "X-Handover-Key"],
)

# ==================== 응답 압축 (2026-08-31) ====================
# 대표 지시 「절대 어떠한 것도 변경되거나 바뀌어선 안 되고 속도 체감만」에 정확히 맞는 수단이다.
# 압축은 **내용을 한 글자도 바꾸지 않는다** — 브라우저가 알아서 풀기 때문에 화면·데이터·동작이 그대로다.
#
# 왜 필요한가(2026-08-31 서버 실측):
#   · 관리자 화면의 업체 목록 응답이 **614곳 · 547KB**. 쿼리는 33.8ms 로 이미 작은데,
#     전송이 사내 유선 45ms · 느린 회선 224ms · 모바일 896ms 로 훨씬 컸다.
#   · nginx 설정에 `gzip on;` **한 줄뿐이고 gzip_types 가 없다** → nginx 기본값은 text/html 뿐이라
#     HTML 은 압축되는데 **API 응답(application/json)은 그대로 나가고 있었다**(설정 원문으로 확인).
#   · 실측 압축률: 547KB → **60KB(11%)**. 전송 45→5ms · 224→25ms · 896→99ms.
#
# ⚠️ nginx 를 고치지 않고 앱에서 한다. nginx 는 ③ 광고센터와 함께 쓰는 자원이라
#    건드리려면 사전 통지가 필요하고(CLAUDE.md), 여기서 하면 우리 저장소 안에서 끝난다.
#    앱이 Content-Encoding 을 붙여 보내면 nginx 는 그대로 통과시킨다(이중 압축 없음).
#
# ⚠️ compresslevel 을 6 으로 낮춘다. 기본값 9 는 실측 25~44ms 가 걸려,
#    사내 유선에서는 아낀 전송 시간(40ms)을 CPU 로 도로 까먹는다.
#    6 은 **6ms 에 60KB** 로 사실상 같은 크기다 — 여기서 기본값을 쓰면 손해다.
#    ⚠️ 그런데 이 인자는 starlette 버전에 따라 없을 수 있다. 없는데 넘기면 기동이 통째로 죽으므로
#       서명을 먼저 확인하고 넘긴다(add_middleware 는 즉시 생성하지 않아 try/except 로는 못 잡는다).
#
# ⚠️ minimum_size=500 — 작은 응답까지 압축하면 헤더 때문에 오히려 커지고 CPU 만 쓴다.
_gzip_kwargs = {"minimum_size": 500}
try:
    import inspect as _inspect
    if "compresslevel" in _inspect.signature(GZipMiddleware.__init__).parameters:
        _gzip_kwargs["compresslevel"] = 6
except Exception:
    pass
app.add_middleware(GZipMiddleware, **_gzip_kwargs)
logger.info(f"🗜  응답 압축 활성화 — {_gzip_kwargs}")

# API 키 인증 미들웨어 등록
app.add_middleware(ApiKeyAuthMiddleware)

# v3 라우터 등록 (인증/광고주/보고서)
app.include_router(auth_router)
app.include_router(clients_router)
app.include_router(reports_router)
app.include_router(cd_router)
app.include_router(chat_router)
app.include_router(seo_generate_router)
app.include_router(collector_router)  # 브라우저 수집기(크롬 확장) — 2026-08-03 쇼핑 API 종료 대응
from collector_v2 import router as collector_v2_router   # 🧭 중앙 배정 v2(코덱스 이식 2차 · env 스위치 꺼지면 INACTIVE)
app.include_router(collector_v2_router)
from human_view_routes import router as human_view_router   # 📖 관리팀 순위 읽기 도우미(사람이 넘긴 화면 · 네이버 요청 0)
app.include_router(human_view_router)
handover_transfer_service = HandoverTransferService(DB_PATH)
app.include_router(
    create_handover_router(
        handover_transfer_service,
        os.getenv("HANDOVER_TRANSFER_API_KEY", ""),
    )
)


# ==================== 유저 격리 헬퍼 ====================

def _is_admin(user: dict) -> bool:
    """관리자(admin/superadmin) 여부 확인"""
    return user.get("role") in ("admin", "superadmin")


def _verify_keyword_ownership(keyword_id: int, current_user: dict):
    """키워드 → 상품 → 사용자 소유권 체인 검증"""
    if _is_admin(current_user):
        return True
    from database import _get_conn
    conn = _get_conn()
    try:
        row = conn.execute("""
            SELECT tp.user_id FROM tracked_keywords tk
            JOIN tracked_products tp ON tk.product_id = tp.id
            WHERE tk.id = ?
        """, (keyword_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="키워드를 찾을 수 없습니다.")
        if row["user_id"] != current_user.get("id"):
            raise HTTPException(status_code=403, detail="해당 데이터에 대한 접근 권한이 없습니다.")
        return True
    finally:
        conn.close()


# ==================== 요청/응답 모델 ====================

class ProductAddRequest(BaseModel):
    product_url: str
    keywords: List[str]
    # 분석 화면에서 이미 확보한 실제 스토어명(상세 HTML·광고주 리포트) — 등록 시
    # 쇼핑 검색으로 이름을 못 구해 URL 슬러그가 저장되는 문제의 예방 힌트(선택)
    store_name_hint: Optional[str] = None
    # 이 상품이 어느 업체 것인지 (2026-08-27 대표 지시).
    # ⚠️ 종전엔 이 칸 자체가 없어 **등록하는 순간부터 주인이 없는** 상품이 생겼다.
    #    그렇게 쌓인 것이 126개고, 주인을 모르면 계약이 끝나도 뺄 근거가 없어
    #    영원히 순위를 잰다. 그래서 등록 자리에서 업체를 함께 받는다.
    # ⚠️ 서버에서 필수로 막지는 않는다 — 옛 화면(브라우저 캐시)이 이 값을 안 보내면
    #    등록이 통째로 막힌다. 대신 못 이으면 응답에 그 사실을 실어 화면이 경고한다.
    client_id: Optional[int] = None
    # nvMid — 네이버 쇼핑 상품 고유번호 (2026-09-18 대표 확정 「필수로 입력해야만 추적 작동」).
    # ⚠️ 우리가 종전에 저장하던 product_id 는 **스마트스토어 채널번호**라 순위 매칭 1순위가
    #    항상 빗나갔다(실측: 목표 807건 중 1순위 0건). 자세한 경위는 backend/nvmid.py 머리말.
    nv_mid: Optional[str] = None

    @field_validator('product_url')
    @classmethod
    def validate_url(cls, v):
        if not v or len(v) > 2000:
            raise ValueError('유효한 상품 URL을 입력하세요')
        if not v.startswith(('http://', 'https://')):
            raise ValueError('URL은 http:// 또는 https://로 시작해야 합니다')
        return v

    @field_validator('keywords')
    @classmethod
    def validate_keywords(cls, v):
        if not v or len(v) == 0:
            raise ValueError('키워드를 1개 이상 입력하세요')
        if len(v) > 20:
            raise ValueError('키워드는 최대 20개까지 등록 가능합니다')
        for kw in v:
            if not kw.strip() or len(kw) > 100:
                raise ValueError(f'유효하지 않은 키워드: {kw[:30]}')
        return v

class RankCheckRequest(BaseModel):
    keyword: str
    product_url: str
    check_type: str = "realtime"  # realtime | daily

    @field_validator('keyword')
    @classmethod
    def validate_keyword(cls, v):
        if not v or not v.strip() or len(v) > 100:
            raise ValueError('유효한 키워드를 입력하세요 (1~100자)')
        return v.strip()

    @field_validator('product_url')
    @classmethod
    def validate_url(cls, v):
        if not v or not v.startswith(('http://', 'https://')):
            raise ValueError('유효한 상품 URL을 입력하세요')
        return v

class NotificationSettingsRequest(BaseModel):
    notify_enabled: Optional[bool] = None
    receiver_phone: Optional[str] = None
    report_time: Optional[str] = None  # "HH:MM" 형식

    @field_validator('receiver_phone')
    @classmethod
    def validate_phone(cls, v):
        if v is not None and v != "":
            cleaned = re.sub(r'[^0-9]', '', v)
            if not re.match(r'^01[0-9]\d{7,8}$', cleaned):
                raise ValueError('유효한 전화번호 형식이 아닙니다 (예: 01012345678)')
        return v

    @field_validator('report_time')
    @classmethod
    def validate_report_time(cls, v):
        if v is not None and v != "":
            match = re.match(r'^(\d{1,2}):(\d{2})$', v)
            if not match:
                raise ValueError('시간 형식이 올바르지 않습니다 (예: 09:00)')
            hour, minute = int(match.group(1)), int(match.group(2))
            if hour < 0 or hour > 23 or minute < 0 or minute > 59:
                raise ValueError('유효한 시간 범위가 아닙니다 (00:00 ~ 23:59)')
        return v


# ==================== API 엔드포인트 ====================


# ── 쇼핑 크롤 공유 헬퍼 (과부하 방지) ──────────────────────────────
# 여러 직원/워커(uvicorn 5개)가 같은 키워드를 짧은 시간에 크롤하면 네이버 쇼핑 API를
# 중복 호출한다. 이를 3시간 DB 공유 캐시(database.shopping_search_cache)로 1회로 합쳐
# 일일 한도(25,000) 소진·과부하를 막는다.
#   - read_cache=True : 캐시 우선(분석·스냅샷용, 3시간 staleness 허용)
#   - read_cache=False: 항상 새로 크롤(실시간 조회용)하되 결과는 캐시에 채워 후속 분석과 공유
# 캐시 조회/저장 실패는 전부 방어적으로 무시하고 직접 크롤로 폴백 → 기능은 절대 멈추지 않음.
def _shared_crawl(keyword: str, max_results: int = 500, read_cache: bool = True, ttl: int = None,
                  enqueue_on_miss: bool = True) -> list:
    # ⚠️ enqueue_on_miss — 기본 True(직원 화면은 종전 그대로: 수집분이 없으면 큐에 넣는다).
    #    배치가 이 함수를 빌려 쓸 때만 False 로 불러 자기 일을 큐에 되돌려 넣지 않게 한다(2026-09-12).
    from naver_crawler import search_products as _sp
    products = None
    cache_ok = False
    try:
        from database import get_cached_shopping_search, save_cached_shopping_search
        cache_ok = True
        if read_cache:
            products = get_cached_shopping_search(keyword, max_results, ttl=ttl)
            if products is not None:
                logger.info(f"[크롤캐시] 히트 '{keyword}' ({len(products)}개) — 네이버 재호출 없음")
    except Exception as _ce:
        logger.warning(f"[크롤캐시] 우회(직접 크롤): {_ce}")
        products, cache_ok = None, False
    if products is None:
        products = _sp(keyword, max_results=max_results, retry_on_429=True,
                       enqueue_on_miss=enqueue_on_miss)
        if cache_ok:
            try:
                save_cached_shopping_search(keyword, max_results, products)
            except Exception as _ce:
                logger.warning(f"[크롤캐시] 저장 우회: {_ce}")
    return products


# --- 실시간 순위 조회 ---
@app.post("/api/rank/check")
def check_rank(req: RankCheckRequest, current_user: dict = Depends(get_current_user)):
    """키워드 + 상품URL로 실시간 순위 조회 (인증 필수, viewer 제한은 handleSearch에서 관리)"""
    try:
        product_info = get_product_info(req.product_url, keyword=req.keyword)
        # 호출 다이어트(2026-07): '항상 신규 크롤(5콜)' → 10분 단기 캐시 허용.
        # 네이버 쇼핑 순위는 분 단위로 변하지 않아 실시간성 손실 없이 검색 API 소모를 크게 줄임.
        _prods = _shared_crawl(req.keyword, 500, ttl=600)
        rank, page, competitors = find_product_rank(
            keyword=req.keyword,
            product_url=req.product_url,
            max_pages=5,
            product_name=product_info.get("product_name", ""),
            cached_products=_prods,
        )
        analysis = generate_rank_analysis(rank, None, competitors, product_info)

        return {
            "success": True,
            "data": {
                "keyword": req.keyword,
                "product_url": req.product_url,
                "rank_position": rank,
                "page_number": page,
                "product_info": product_info,
                "top_competitors": competitors[:5],
                "analysis": analysis,
                "checked_at": datetime.now().isoformat(),
            }
        }
    except Exception as e:
        logger.error(f"순위 조회 실패: {e}")
        raise HTTPException(status_code=500, detail="순위 조회 중 오류가 발생했습니다.")


# --- 키워드별 노출 순위 분석 ---
class KeywordExposureRequest(BaseModel):
    product_url: str
    product_name: str = ""
    keyword: str = ""
    extra_keywords: List[str] = []   # 연관/황금 키워드 등 추가 후보 (대체 추천용)

@app.post("/api/rank/keyword-exposure")
def keyword_exposure(req: KeywordExposureRequest, current_user: dict = Depends(get_current_user)):
    """상품명에서 키워드를 추출하고 각 키워드별 노출 순위를 조회"""
    import re, concurrent.futures
    try:
        # 상품명 확보
        product_name = req.product_name
        if not product_name:
            info = get_product_info(req.product_url, keyword=req.keyword)
            product_name = info.get("product_name", "")
        if not product_name:
            return {"success": False, "detail": "상품명을 가져올 수 없습니다."}

        # 상품명에서 키워드 토큰 추출
        # 특수문자/괄호 제거, 숫자+단위 합치기
        clean = re.sub(r'[^\w\s가-힣]', ' ', product_name)
        tokens = [t for t in clean.split() if len(t) >= 2]

        # 1단어 + 2단어 조합 키워드 생성
        keywords = set()
        for t in tokens:
            # 순수 숫자만인 토큰 제외
            if not re.match(r'^\d+$', t):
                keywords.add(t)
        for i in range(len(tokens) - 1):
            combo = tokens[i] + ' ' + tokens[i+1]
            if not re.match(r'^\d+\s\d+$', combo):
                keywords.add(combo)

        # 후보 키워드 구성: 검색한 '메인 키워드'를 맨 앞에 포함(그 키워드의 노출 여부를
        #   함께 보여줘야 함) + 연관/황금 키워드(추가) + 상품명 키워드, 최대 10개
        main_kw_raw = (req.keyword or "").strip()
        main_kw = main_kw_raw.lower()
        extra = [k.strip() for k in (req.extra_keywords or []) if k and k.strip()]
        # R6: 내 상품 키워드(메인+상품명 토큰)를 우선 채우고, 연관/급상승(extra)은 '참고용'으로 뒤에.
        #     노출률 분모는 내 상품 키워드만 사용 → 사과·양하 같은 무관 연관어로 노출률이 왜곡되던 문제 방지.
        own_candidates, _seen = [], set()
        if main_kw_raw:
            own_candidates.append(main_kw_raw)
            _seen.add(main_kw)
        for k in sorted(keywords):
            kl = k.strip().lower()
            if not kl or kl in _seen:
                continue
            _seen.add(kl)
            own_candidates.append(k.strip())
            if len(own_candidates) >= 6:  # 후보 축소(10→6): 라이브 크롤 수를 줄여 예산 내 완주율↑·스피너 단축
                break
        ref_candidates = []
        for k in extra:
            kl = k.strip().lower()
            if not kl or kl in _seen:
                continue
            _seen.add(kl)
            ref_candidates.append(k.strip())
            if len(own_candidates) + len(ref_candidates) >= 8:  # 총 12→8
                break
        candidates = own_candidates + ref_candidates
        own_set = set(c.strip().lower() for c in own_candidates)

        if not candidates:
            return {"success": True, "data": {"product_name": product_name, "results": [], "recommended": []}}

        # 병렬로 순위 조회 (max_pages=2 = 상위 200위까지, find_product_rank는 429 재시도 적용됨)
        # ⚠️ 부하/속도: 키워드 여러 개를 라이브로 조회하므로 200위로 제한(400→200)해
        #    호출량을 절반으로 줄여 응답을 빠르게(스피너 단축)·429 완화. 상품 자체 키워드는
        #    통상 상위 200위 안에서 노출되므로 실사용 손실은 작다.
        results = []
        def check_one(kw):
            try:
                _prods = _shared_crawl(kw, 200)  # 공유 캐시(3h) → 반복/동시 노출조회 중복 크롤 제거
                rank, page, _ = find_product_rank(kw, req.product_url, max_pages=2, cached_products=_prods)
                # measured — 그 키워드의 쇼핑 목록이 있어 실제로 재 본 것인가(2026-11-16 가산).
                #   목록이 비면 순위가 None 이어도 「200위 밖」이 아니라 「못 잼」이다(수집 쉼 · 11/5~).
                return {"keyword": kw, "rank": rank, "page": page, "measured": bool(_prods)}
            except Exception:
                return {"keyword": kw, "rank": None, "page": None, "measured": False}

        # ⏱️ 벽시계 예산: 이 시간 안에 끝난 키워드만 모으고, 지연된 키워드는 '미조회(None)'로 채워
        #    '부분 결과라도 항상 반환'한다. 느린 네이버 조회로 요청이 프록시 타임아웃(≈60s)에 걸려
        #    노출 분석 섹션이 통째로 사라지던 문제 방지(504 대신 부분 성공).
        # 후보를 8개로 줄이고 워커를 6으로 늘려(≈2웨이브) 대부분 예산 안에 끝나게 한다.
        # 예산은 12→18s로(FE 25s 타임아웃·프록시 60s보다 여유) 상향해 마지막 웨이브까지 완주율↑.
        EXPOSURE_BUDGET_SEC = 18
        executor = concurrent.futures.ThreadPoolExecutor(max_workers=6)
        futures = {executor.submit(check_one, kw): kw for kw in candidates}
        done_kws = set()
        try:
            for future in concurrent.futures.as_completed(futures, timeout=EXPOSURE_BUDGET_SEC):
                results.append(future.result())
                done_kws.add(futures[future])
        except concurrent.futures.TimeoutError:
            logger.warning(
                f"keyword-exposure 예산({EXPOSURE_BUDGET_SEC}s) 초과 — 부분 결과 반환 "
                f"({len(done_kws)}/{len(candidates)} 키워드)"
            )
        # 예산 내 미완료 키워드는 미조회(None)로 채워 부분 결과 유지
        for _fut, _kw in futures.items():
            if _kw not in done_kws:
                results.append({"keyword": _kw, "rank": None, "page": None, "measured": False})
        executor.shutdown(wait=False, cancel_futures=True)

        # 내 상품 키워드 vs 참고(연관/급상승) 구분
        for r in results:
            r["source"] = "own" if r["keyword"].strip().lower() in own_set else "related"

        # 순위 있는 것 우선, 순위순 정렬
        results.sort(key=lambda x: (x["rank"] is None, x["rank"] or 9999))

        # 대체 추천: 노출 중인(순위 있는) '메인 키워드 외' 키워드 상위 5개
        recommended = [r for r in results if r["rank"] is not None and r["keyword"].strip().lower() != main_kw][:5]

        own_results = [r for r in results if r["source"] == "own"]
        return {
            "success": True,
            "data": {
                "product_name": product_name,
                "keyword": req.keyword,
                # 노출률 분모 = 내 상품 키워드만(무관 연관어 제외 — R6)
                "total_keywords": len(own_candidates),
                "exposed_count": sum(1 for r in own_results if r["rank"] is not None),
                # 실제로 재 본 내 상품 키워드 수 — 0 이면 화면은 「못 잼」(노출률 0% 로 그리지 않는다)
                "measured_count": sum(1 for r in own_results if r.get("measured")),
                "results": results,
                "recommended": recommended,
            }
        }
    except Exception as e:
        logger.error(f"키워드 노출 분석 실패: {e}")
        raise HTTPException(status_code=500, detail="키워드 노출 분석 중 오류가 발생했습니다.")


# --- nvMid 자동 찾기 (2026-09-18) ---
class NvMidLookupRequest(BaseModel):
    product_url: str
    keywords: List[str] = []


@app.post("/api/products/nvmid-lookup")
def nvmid_lookup(req: NvMidLookupRequest, current_user: dict = Depends(get_current_user)):
    """상품 주소로 **이미 모아 둔 수집분**에서 nvMid 를 되찾는다.

    ⚠️ **네이버에 요청하지 않는다.** 최근 14일 수집분(우리가 가진 것)만 본다 —
       그래서 눌러도 418·캡차 위험이 0 이다.
    ⚠️ 못 찾았을 때 **왜인지 구분해 돌려준다**. 「없다」와 「지금 안 된다」를 섞으면
       직원이 할 일을 못 고른다(이 저장소가 반복해 데인 지점).
    """
    url = (req.product_url or "").strip()
    if not url:
        raise HTTPException(status_code=400, detail="상품 URL 을 먼저 넣어 주세요.")
    conn = None
    try:
        import sqlite3 as _sq
        from nvmid import lookup_from_collected
        conn = _sq.connect(DB_PATH, timeout=10)
        conn.row_factory = _sq.Row
        got = lookup_from_collected(conn, url, req.keywords or [])
    except Exception as e:
        logger.warning(f"nvMid 자동 찾기 실패: {e}")
        raise HTTPException(status_code=500, detail="자동 찾기 중 오류가 발생했습니다.")
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass

    reason = got.get("reason") or ""
    if got.get("nv_mid"):
        return {"success": True, "data": {
            "nv_mid": got["nv_mid"], "keyword": got.get("keyword") or "",
            "rank": got.get("rank"), "found": True,
            "message": (f"확인됨 — 최근 수집분 「{got.get('keyword') or ''}」"
                        + (f" {got.get('rank')}위" if got.get("rank") else "")
                        + "에서 이 번호를 봤습니다"),
        }}

    # ⚠️ 못 찾은 이유를 **사람 말로** 돌려준다. 셋 다 다음에 할 일이 다르다.
    msg = {
        "no-channel-id": "이 주소에서는 상품번호를 못 뽑았습니다. 스마트스토어 상품 주소"
                         "(…/products/숫자) 또는 네이버 쇼핑 주소를 넣어 주세요.",
        "not-collected": "이 키워드를 아직 수집하지 않아 찾을 수 없습니다. 네이버 쇼핑에서"
                         " 그 키워드로 검색해 내 상품을 열고, 주소의 nvMid= 뒤 숫자를 넣어 주세요.",
        "not-in-serp": "수집한 결과 안에 이 상품이 없습니다 — 그 키워드에서 300위 밖일 수 있습니다."
                       " 네이버 쇼핑에서 상품을 직접 열어 주소의 nvMid= 뒤 숫자를 넣어 주세요.",
    }.get(reason, "찾지 못했습니다. nvMid 를 직접 넣어 주세요.")
    return {"success": True, "data": {"nv_mid": "", "keyword": "", "rank": None,
                                      "found": False, "reason": reason, "message": msg}}


# --- 상품 추적 등록 ---
@app.post("/api/products/track")
def track_product(req: ProductAddRequest, background_tasks: BackgroundTasks, current_user: dict = Depends(get_current_user)):
    """상품 + 키워드 추적 등록 (유저별 격리)

    ⚠️ 업체(client_id)는 **필수**다(2026-08-28 대표 확정 「업체명 기재 필수로 해줘」).
       종전엔 선택값이라 화면에 칸이 없어도 등록이 됐고, 그렇게 **주인이 없는 상품 41개**가
       쌓였다. 주인을 모르면 그 업체 계약이 끝나도 추적을 멈출 근거가 없어 계속 수집된다.
       화면(등록 카드)이 1차로 막고, 여기가 최종 방어선이다 — 옛 화면이 캐시로 남아 있어도
       업체 없는 등록은 여기서 거절되고 사람에게 새로고침을 안내한다.
    """
    if not req.client_id:
        raise HTTPException(
            status_code=400,
            detail="업체를 선택해야 등록됩니다. 화면을 새로고침(⌘⇧R)한 뒤 "
                   "「＋ 추적 상품 등록」의 업체 칸에서 업체를 고르고 다시 등록해 주세요.",
        )
    # ── nvMid 필수 (2026-09-18 대표 확정) ──
    # ⚠️ **새로 등록하는 것만** 막는다. 이미 등록된 443개는 그대로 추적한다(대표 확정 A안) —
    #    소급해 막으면 오늘부터 순위가 안 쌓이고 광고주 보고서가 빈다.
    # ⚠️ 업체 칸과 같은 이유로 여기가 최종 방어선이다 — 옛 화면이 캐시로 남아 이 값을
    #    안 보내도 여기서 거절되고 사람에게 새로고침을 안내한다.
    from nvmid import normalize as _nv_norm, is_valid as _nv_ok
    _nv = _nv_norm(req.nv_mid)
    _nv_source = "request" if _nv else ""
    if not _nv:
        # ── 신고 #275 (2026-09-23) — 이미 등록한 같은 상품에 키워드만 더하는 요청은 「새 등록」이 아니다 ──
        # 9/18 확정은 「새로 등록하는 것만 막는다」였는데 이 자리는 nvMid 없는 요청을 **전부** 막았다.
        # 분석 화면 버튼(TrackRegisterButton)은 nvMid 칸이 없어 9/18 부터 누를 때마다 400 이었다
        # (실측: 9/22 7건 · 9/23 3건 · 성공 0건 — 응답 303바이트 = 전부 이 문구).
        # 이 요청이 고칠 행(같은 주소·같은 직원 = add_tracked_product 가 찾는 그 행)에 nvMid 가
        # 이미 있으면 그 값을 쓴다. ⚠️ 새 상품은 종전대로 거절한다 — 대표 확정 ③ 그대로.
        _nvc = None
        try:
            import sqlite3 as _nvsq
            from nvmid import existing_for as _nv_existing
            _nvc = _nvsq.connect(DB_PATH, timeout=10)
            _nv = _nv_existing(_nvc, req.product_url, current_user["id"])
        except Exception as _nve:
            logger.warning(f"[track] 저장된 nvMid 조회 실패(종전대로 거절): {_nve}")
            _nv = ""
        finally:
            if _nvc is not None:
                try:
                    _nvc.close()
                except Exception:
                    pass
        if _nv:
            _nv_source = "existing"
            logger.info("[track] nvMid 없는 요청 — 이미 등록된 같은 상품(같은 주소·같은 직원)의 nvMid 로 처리")
    if not _nv:
        raise HTTPException(
            status_code=400,
            detail="nvMid(네이버 쇼핑 상품번호)를 넣어야 등록됩니다. 화면을 새로고침(⌘⇧R)한 뒤 "
                   "「＋ 추적 상품 등록」의 nvMid 칸에서 「🔎 자동 찾기」를 누르거나, "
                   "네이버 쇼핑에서 그 상품을 열어 주소의 nvMid= 뒤 숫자를 넣어 주세요.",
        )
    if not _nv_ok(_nv):
        raise HTTPException(
            status_code=400,
            detail=f"nvMid 모양이 맞지 않습니다(받은 값 {len(_nv)}자리). "
                   "네이버 쇼핑 상품 주소의 nvMid= 뒤 숫자만 넣어 주세요.",
        )
    try:
        # 상품 정보 가져오기
        product_info = get_product_info(req.product_url)
        product_id_str = extract_product_id_from_url(req.product_url)

        # 스토어명이 URL 슬러그로 남으면(검색 미매칭·페이지 접근 실패) 분석 화면이
        # 이미 확보한 실제 이름(store_name_hint)으로 대체 — 슬러그 저장 신고(2026-08-04) 예방
        _slug = (extract_store_name_from_url(req.product_url) or "").strip()
        _hint = (req.store_name_hint or "").strip()
        _got = (product_info.get("store_name") or "").strip()
        if _hint and _hint.lower() != _slug.lower() and (not _got or _got.lower() == _slug.lower()):
            product_info["store_name"] = _hint

        # DB에 상품 등록 (user_id 포함)
        db_product_id = add_tracked_product(
            product_url=req.product_url,
            product_name=product_info.get("product_name"),
            store_name=product_info.get("store_name"),
            image_url=product_info.get("image_url"),
            price=product_info.get("price"),
            product_id=product_id_str,
            user_id=current_user["id"],
            nv_mid=_nv,
        )

        # 키워드 등록
        # ⚠️ 2026-09-18 대표 확정 — 최대 5개. 상한을 넘기면 **이미 넣은 것은 그대로 두고**
        #    넘긴 것만 돌려준다(전부 되돌리면 직원이 처음부터 다시 넣어야 한다).
        keyword_ids = []
        keyword_rejected = []
        for kw in req.keywords:
            try:
                kid = add_tracked_keyword(db_product_id, kw)
                keyword_ids.append({"keyword": kw, "keyword_id": kid})
            except KeywordLimitError as _ke:
                keyword_rejected.append({"keyword": kw, "reason": str(_ke)})
                logger.info(f"키워드 상한 초과로 건너뜀: {kw}")

        # ── 등록하는 자리에서 업체와 이어 둔다 (2026-08-27 대표 지시) ──
        # 주인을 모르는 상품은 계약이 끝나도 뺄 근거가 없어 영원히 순위를 잰다.
        # 실패해도 등록은 그대로 성립시키고, 못 이었다는 사실만 화면에 돌려준다.
        link = {"linked": False, "client_id": None, "method": None, "reason": ""}
        try:
            from rank_link import link_on_register
            link = link_on_register(db_product_id, req.client_id, current_user["id"])
        except Exception as _le:
            logger.warning(f"등록 시 업체 연결 실패(등록은 성립): {_le}")

        # ── 양방향 즉시 반영 (2026-08-29 대표 확정) ──
        # 상품에 붙인 키워드를 그 업체의 대표 키워드에도 넣어 준다 — 안 넣으면 로직
        # 분석 화면(축B)은 다음 날 나눠 적기 전까지 이 키워드를 모른다.
        # 그만 재기로 억제돼 있던 키워드면 재등록으로 보고 억제도 푼다.
        # 실패해도 상품 등록은 성립(경고 로그만) — 종전 화면 무회귀.
        if link.get("linked") and link.get("client_id"):
            _lcid = link["client_id"]
            _mconn = None
            try:
                import sqlite3 as _sq
                from keyword_mute import muted_set, unmute
                _mconn = _sq.connect(DB_PATH, timeout=10)
                _mconn.row_factory = _sq.Row
                _n = lambda k: "".join(str(k).split()).lower()
                _mconn.execute("BEGIN IMMEDIATE")
                _row = _mconn.execute(
                    "SELECT main_keywords FROM clients WHERE id=?", (_lcid,)).fetchone()
                _mk = [k.strip() for k in ((_row["main_keywords"] if _row else "") or "").split(",") if k.strip()]
                _have = {_n(k) for k in _mk}
                _added = 0
                _muted_now = muted_set(_mconn, _lcid)
                for _kw in req.keywords:
                    _kw = (_kw or "").strip()
                    if not _kw or "," in _kw:      # 쉼표는 목록 파손 — 등록 경로와 같은 이유로 제외
                        continue
                    for _m in [m for m in _muted_now if _n(m) == _n(_kw)]:
                        unmute(_mconn, _lcid, _m)
                    if _n(_kw) not in _have and len(_mk) < 20:   # 직접 등록 상한과 동일
                        _mk.append(_kw)
                        _have.add(_n(_kw))
                        _added += 1
                if _added:
                    _mconn.execute("UPDATE clients SET main_keywords=? WHERE id=?",
                                   (",".join(_mk), _lcid))
                _mconn.commit()
                if _added:
                    logger.info(f"[track] 업체({_lcid}) 대표 키워드 {_added}건 동반 등록(양방향)")
            except Exception as _me:
                logger.warning(f"[track] 업체 키워드 동반 등록 실패(상품 등록은 성립): {_me}")
                try:
                    if _mconn:
                        _mconn.rollback()
                except Exception:
                    pass
            finally:
                try:
                    if _mconn:
                        _mconn.close()
                except Exception:
                    pass

        # 백그라운드에서 첫 순위 체크 실행
        background_tasks.add_task(
            run_initial_rank_check, db_product_id, req.product_url, keyword_ids
        )

        return {
            "success": True,
            "data": {
                "product_id": db_product_id,
                "product_info": product_info,
                "keywords": keyword_ids,
                # ⚠️ 상한을 넘겨 못 넣은 키워드 — **화면이 이걸 안 보여주면
                #    직원은 「넣었는데 왜 없지」로 읽는다.** 구버전 화면은 이 키를
                #    무시하므로 무회귀다(가산만 했다).
                "keywords_rejected": keyword_rejected,
                "link": link,
                # 신고 #275 — nvMid 가 어디서 왔나(request = 화면이 보냄 · existing = 이미 등록된 같은
                #   상품에 저장된 값). 가산 필드라 구버전 화면은 무시한다(무회귀).
                "nv_mid_source": _nv_source,
                "message": ("상품이 등록되었습니다. 첫 순위 체크를 시작합니다."
                            if not keyword_rejected else
                            f"상품이 등록되었습니다. 키워드 {len(keyword_rejected)}개는 "
                            f"상한({MAX_MANUAL_KEYWORDS}개)을 넘겨 등록되지 않았습니다.")
            }
        }
    except Exception as e:
        logger.error(f"상품 등록 실패: {e}")
        raise HTTPException(status_code=500, detail="상품 등록 중 오류가 발생했습니다.")


def run_initial_rank_check(product_id: int, product_url: str, keyword_ids: List[dict]):
    """초기 순위 체크 (백그라운드 - sync로 실행하여 스레드풀 활용)"""
    # 리뷰수 1회 조회 (상품당) — 리뷰 델타 기반 판매추정용. 실패해도 순위체크엔 무영향.
    _review_count = None
    try:
        from naver_crawler import get_review_count
        _review_count = get_review_count(product_url)
    except Exception:
        _review_count = None
    for kw_info in keyword_ids:
        try:
            _prods = _shared_crawl(kw_info["keyword"], 500)  # 공유 캐시(3h) → 과부하 방지
            # ── 수집 실패 가드 (2026-08-04 전수조사에서 발견된 오염 잔존 경로) ──
            # 검색 결과를 하나도 못 받았으면 '순위 없음'이 아니라 '수집 실패'다.
            # 신규 등록 직후엔 키워드가 아직 미수집이라 거의 항상 여기 걸리는데,
            # None 을 저장하면 허위 '미노출' 이력이 남는다(8/1~3 1,992건 오염과 동일 기전).
            # 저장을 건너뛰면 온디맨드 수집(1~5분) 후 재체크 때 정상값이 첫 기록이 된다.
            if not _prods:
                logger.warning(f"초기/재체크 [{kw_info['keyword']}] 검색 결과 0건 — 수집 실패로 보고 순위 저장 건너뜀")
                continue
            # 등록 시 슬러그로 저장된 스토어명을 수집 SERP의 실제 mallName으로 보정
            try:
                from database import heal_tracked_product_info
                heal_tracked_product_info(product_id, product_url, _prods)
            except Exception:
                pass
            rank, page, competitors = find_product_rank(
                keyword=kw_info["keyword"],
                product_url=product_url,
                max_pages=5,
                cached_products=_prods,
            )
            save_ranking(
                product_id=product_id,
                keyword_id=kw_info["keyword_id"],
                keyword=kw_info["keyword"],
                rank_position=rank,
                page_number=page,
                check_type="initial",
                review_count=_review_count
            )
            if competitors:
                save_competitor_snapshot(kw_info["keyword_id"], competitors[:5])
        except Exception as e:
            logger.error(f"초기 순위 체크 실패 [{kw_info['keyword']}]: {e}")


# --- 추적 상품 목록 ---
@app.get("/api/products")
def list_products(current_user: dict = Depends(get_current_user)):
    """추적 중인 상품 목록 (유저별 격리)
    최적화: 빈 상품 정보 재조회를 백그라운드로 분리, 키워드 벌크 조회"""
    import sqlite3
    from database import DB_PATH

    products = get_all_tracked_products(user_id=current_user["id"], is_admin=_is_admin(current_user))

    # --- 최적화: 키워드를 벌크로 한 번에 조회 ---
    if products:
        product_ids = [p["id"] for p in products]
        conn = sqlite3.connect(DB_PATH, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout=30000")
        try:
            placeholders = ','.join('?' * len(product_ids))
            # ⚠️ 2026-09-18 화면 개편 — 키워드별로 **처음 순위가 잡힌 시각**과
            #    **순위 기록 수**를 함께 가산한다(며칠째·「첫 수집 대기」 판정용).
            #    전부 서브쿼리 가산이라 기존 필드·구버전 화면 무회귀(가산만).
            all_keywords = conn.execute(f"""
                SELECT tk.*,
                    (SELECT r.rank_position FROM rankings r
                     WHERE r.keyword_id = tk.id
                     ORDER BY r.checked_at DESC LIMIT 1) as latest_rank,
                    (SELECT r.checked_at FROM rankings r
                     WHERE r.keyword_id = tk.id
                     ORDER BY r.checked_at DESC LIMIT 1) as last_checked,
                    (SELECT MIN(r.checked_at) FROM rankings r
                     WHERE r.keyword_id = tk.id) as first_checked,
                    (SELECT COUNT(*) FROM rankings r
                     WHERE r.keyword_id = tk.id) as record_count
                FROM tracked_keywords tk
                WHERE tk.product_id IN ({placeholders})
                ORDER BY tk.created_at ASC
            """, product_ids).fetchall()

            # product_id별로 그룹핑
            kw_map = {}
            try:
                import rank_staleness as _rs
            except Exception:
                _rs = None
            for kw in all_keywords:
                kw_dict = dict(kw)
                # 오래된 순위(2026-09-28) — 마지막 확인이 2일 전 이전이면 표시(값은 그대로 · additive)
                if _rs is not None:
                    _sd = _rs.stale_days(kw_dict.get('last_checked'))
                    kw_dict['stale_days'] = _sd
                    kw_dict['stale'] = _rs.is_stale(_sd)
                pid = kw_dict['product_id']
                kw_map.setdefault(pid, []).append(kw_dict)
        finally:
            conn.close()
    else:
        kw_map = {}

    result = []
    needs_info_update = []  # 빈 상품명 목록 (백그라운드 처리용)

    for p in products:
        p["keywords"] = kw_map.get(p["id"], [])
        # 2026-09-18 화면 개편 — 이 상품의 **최초 추적 시작**(키워드 중 가장 이른 첫 기록).
        #   순위가 한 번도 안 잡혔으면(전부 첫 수집 대기) None. 화면은 이걸로 「며칠째」를 센다.
        #   ⚠️ created_at(등록일)과 다르다 — 등록만 하고 아직 한 번도 안 잰 상품이 있다.
        _firsts = [k.get("first_checked") for k in p["keywords"] if k.get("first_checked")]
        p["tracking_started_at"] = min(_firsts) if _firsts else None

        # 상품명이 비어있거나 스토어명이 URL 슬러그(등록 시 확보 실패 잔재)면
        # 목록에 추가 (응답은 즉시 반환, 업데이트는 백그라운드)
        _slug = (extract_store_name_from_url(p.get("product_url") or "") or "").strip().lower()
        _store = (p.get("store_name") or "").strip()
        if (not p.get("product_name") or p["product_name"].strip() == ''
                or not _store or _store.lower() == _slug):
            needs_info_update.append(p)

        result.append(p)

    # 빈 상품 정보는 백그라운드에서 업데이트 (응답 지연 방지)
    if needs_info_update:
        from starlette.background import BackgroundTask

        # def(동기)로 둬야 Starlette가 스레드풀에서 실행 → 블로킹 get_product_info가
        # 이벤트 루프를 막지 않음 (async def면 루프에서 await되어 워커 전체가 멈춤)
        def _update_empty_products(items):
            for p in items:
                try:
                    keywords = p.get("keywords", [])
                    search_keyword = keywords[0]["keyword"] if keywords and isinstance(keywords[0], dict) else ""
                    info = get_product_info(p["product_url"], keyword=search_keyword)
                    slug = (extract_store_name_from_url(p.get("product_url") or "") or "").strip().lower()
                    cur_name = (p.get("product_name") or "").strip()
                    cur_store = (p.get("store_name") or "").strip()
                    new_name = (info.get("product_name") or "").strip()
                    new_store = (info.get("store_name") or "").strip()
                    # 이름은 비었을 때만 채우고, 스토어명은 슬러그/빈 값을 실제 이름으로만 교체
                    # (정상 값은 절대 덮지 않음 · 재조회가 또 슬러그를 주면 쓰기 생략)
                    name_fix = bool(new_name) and not cur_name
                    store_fix = (bool(new_store) and new_store.lower() != slug
                                 and (not cur_store or cur_store.lower() == slug))
                    if not name_fix and not store_fix:
                        continue
                    conn2 = sqlite3.connect(DB_PATH, timeout=10)
                    try:
                        conn2.execute("PRAGMA busy_timeout=30000")
                        conn2.execute("""
                            UPDATE tracked_products SET
                                product_name=?, store_name=?,
                                image_url=COALESCE(NULLIF(image_url,''), ?),
                                price=CASE WHEN COALESCE(price,0)=0 THEN ? ELSE price END,
                                updated_at=datetime('now','localtime')
                            WHERE id=?
                        """, (new_name if name_fix else cur_name,
                              new_store if store_fix else cur_store,
                              info.get("image_url") or "", info.get("price") or 0, p["id"]))
                        conn2.commit()
                        logger.info(f"[bg] 상품 정보 보정: ID={p['id']} → "
                                    f"{(new_name if name_fix else cur_name)[:30]} / {(new_store if store_fix else cur_store)[:20]}")
                    finally:
                        conn2.close()
                except Exception as e:
                    logger.warning(f"[bg] 상품 정보 재조회 실패: ID={p['id']}: {e}")

        background_tasks_obj = BackgroundTask(_update_empty_products, needs_info_update)
        from starlette.responses import JSONResponse
        return JSONResponse(
            content={"success": True, "data": result},
            background=background_tasks_obj
        )

    return {"success": True, "data": result}


# --- 상품 삭제 ---
@app.delete("/api/products/{product_id}")
def remove_product(product_id: int, current_user: dict = Depends(get_current_user)):
    """추적 상품 삭제 (소유권 확인)"""
    delete_tracked_product(product_id, user_id=current_user["id"], is_admin=_is_admin(current_user))
    return {"success": True, "message": "상품이 삭제되었습니다."}


# ==================== 「추적 안 됨」 정리함 (신고 #248 후속 · 2026-09-01 대표 확정) ====================
# 진입은 순위 추적 화면 배너 하나뿐이고, 0건이면 배너도 안 뜬다.
# 파괴 동작은 전부 「내리기」 계열 — 하드 삭제 없음(대표 확정 「내리기로 통일」).
# 판정·처분 로직은 blocked_products.py(표준 라이브러리) — 게이트가 실제로 돌려 검사한다.


def _tray_conn():
    import sqlite3 as _sq
    c = _sq.connect(DB_PATH, timeout=15)
    c.row_factory = _sq.Row          # blocked_products 는 Row 접근을 전제로 한다
    c.execute("PRAGMA busy_timeout=15000")
    return c


@app.get("/api/products/blocked")
def blocked_products_list(current_user: dict = Depends(get_current_user)):
    """정리함 목록 — 자격 없는 업체에만 이어진 상품(stuck) + 내려간 상품(shelved)."""
    conn = _tray_conn()
    try:
        from blocked_products import list_blocked
        return {"success": True, **list_blocked(conn)}
    except Exception as e:
        logger.error(f"[blocked-tray] 목록 실패: {e}")
        raise HTTPException(status_code=500, detail=str(e))
    finally:
        conn.close()


@app.post("/api/products/{product_id}/shelve")
def shelve_product(product_id: int, current_user: dict = Depends(get_current_user)):
    """상품 내리기 — 지우지 않는다. 수집·기록에서 빠지고 「내려간 상품」 칸으로 간다."""
    conn = _tray_conn()
    try:
        from blocked_products import shelve
        ok = shelve(conn, product_id)
        conn.commit()
        if not ok:
            raise HTTPException(status_code=404, detail="상품이 없거나 이미 내려가 있습니다.")
        logger.info(f"[blocked-tray] 상품 {product_id} 내림 (by user {current_user['id']})")
        return {"success": True, "message": "내렸습니다 — 기록은 남아 있고 되돌릴 수 있습니다."}
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"[blocked-tray] 내리기 실패 [{product_id}]: {e}")
        raise HTTPException(status_code=500, detail=str(e))
    finally:
        conn.close()


class RelinkRequest(BaseModel):
    client_id: int


@app.post("/api/products/{product_id}/relink")
def relink_product(product_id: int, req: RelinkRequest,
                   current_user: dict = Depends(get_current_user)):
    """업체 연결(+내려가 있으면 되살리기).

    ⚠️ 연결은 등록 화면과 **같은 함수**(rank_link.link_on_register, manual)를 쓴다 —
       여기서 규칙을 새로 만들면 어느 쪽 연결이 맞는지 알 수 없게 된다.
    ⚠️ 자격 없는 업체로 이으면 되살려도 그대로 「추적 안 됨」이다 — 400 으로 막고 이유를 말한다.
    """
    conn = _tray_conn()
    try:
        from tracking_eligibility import eligible_client_ids
        if req.client_id not in set(eligible_client_ids(conn)):
            raise HTTPException(status_code=400,
                                detail="그 업체는 지금 추적 자격이 없습니다(계약 만료·홀딩 등) — 다른 업체를 골라 주세요.")
    finally:
        conn.close()

    from rank_link import link_on_register
    link = link_on_register(product_id, req.client_id, current_user["id"])
    if not (link or {}).get("linked"):
        raise HTTPException(status_code=500, detail="연결에 실패했습니다 — 잠시 후 다시 시도해 주세요.")

    conn = _tray_conn()
    try:
        from blocked_products import revive
        r = revive(conn, product_id)
        conn.commit()
        revived = bool(r.get("ok"))
        logger.info(f"[blocked-tray] 상품 {product_id} → 업체 {req.client_id} 연결"
                    f"{' + 되살림' if revived else ''} (by user {current_user['id']})")
        return {"success": True, "revived": revived,
                "message": ("연결했고 되살렸습니다 — 다음 수집 슬롯부터 다시 잽니다."
                            if revived else "연결했습니다.")}
    except Exception as e:
        logger.error(f"[blocked-tray] 되살리기 실패 [{product_id}]: {e}")
        raise HTTPException(status_code=500, detail=str(e))
    finally:
        conn.close()


@app.post("/api/products/{product_id}/revive")
def revive_product(product_id: int, current_user: dict = Depends(get_current_user)):
    """되살리기 — 자격 있는 업체에 이어진 내려간 상품만. 아니면 이유를 400 으로 말한다."""
    conn = _tray_conn()
    try:
        from blocked_products import revive
        r = revive(conn, product_id)
        conn.commit()
        if not r.get("ok"):
            raise HTTPException(status_code=400, detail=r.get("reason") or "되살릴 수 없습니다.")
        logger.info(f"[blocked-tray] 상품 {product_id} 되살림 (by user {current_user['id']})")
        return {"success": True, "message": "되살렸습니다 — 다음 수집 슬롯부터 다시 잽니다."}
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"[blocked-tray] 되살리기 실패 [{product_id}]: {e}")
        raise HTTPException(status_code=500, detail=str(e))
    finally:
        conn.close()


# --- 키워드 개별 삭제 (건의 2026-07-22, 이예은) ---
@app.delete("/api/keywords/{keyword_id}")
def remove_keyword(keyword_id: int, current_user: dict = Depends(get_current_user)):
    """추적 키워드 1개 삭제 — 소유권 검증 + 마지막 1개 보호.
    남기는 다른 키워드의 순위 이력은 유지되고, 해당 키워드의 이력만 함께 삭제된다.
    키워드 0개 상품을 막기 위해 마지막 1개는 삭제 불가(상품 정리는 상품 삭제 사용)."""
    _verify_keyword_ownership(keyword_id, current_user)  # 404/403 처리
    info = get_keyword_product_and_count(keyword_id)
    if not info:
        raise HTTPException(status_code=404, detail="키워드를 찾을 수 없습니다.")
    if info["count"] <= 1:
        raise HTTPException(
            status_code=400,
            detail="마지막 키워드는 삭제할 수 없습니다. 상품 전체를 정리하려면 상품 삭제를 이용하세요."
        )
    delete_tracked_keyword(keyword_id)
    return {"success": True, "message": "키워드가 삭제되었습니다."}


# --- 순위 이력 조회 ---
@app.get("/api/rank/history/{keyword_id}")
def rank_history(keyword_id: int, days: int = 30, current_user: dict = Depends(get_current_user)):
    """키워드별 순위 변동 이력 (소유권 검증)"""
    _verify_keyword_ownership(keyword_id, current_user)
    days = min(max(days, 1), 365)
    history = get_ranking_history(keyword_id, days=days)
    return {"success": True, "data": history}


# --- 수동 순위 체크 ---
@app.post("/api/rank/refresh/{product_id}")
def refresh_rank(product_id: int, background_tasks: BackgroundTasks, current_user: dict = Depends(get_current_user)):
    """특정 상품의 모든 키워드 순위 재체크"""
    products = get_all_tracked_products(user_id=current_user["id"], is_admin=_is_admin(current_user))
    product = next((p for p in products if p["id"] == product_id), None)
    if not product:
        raise HTTPException(status_code=404, detail="상품을 찾을 수 없습니다.")

    keywords = get_keywords_for_product(product_id)
    kw_list = [{"keyword": k["keyword"], "keyword_id": k["id"]} for k in keywords]

    background_tasks.add_task(
        run_initial_rank_check, product_id, product["product_url"], kw_list
    )

    return {"success": True, "message": "순위 재체크를 시작합니다."}


# --- 키워드 볼륨 조회 ---
# ── 파워링크 순위별 입찰가 (건의 2026-07-22) — 1시간 메모리 캐시(예상 실적을 덜 받은 답은 5분만) ──
import threading as _bid_threading
_bid_cache = {}
_bid_cache_lock = _bid_threading.Lock()


class BidEstimateRequest(BaseModel):
    keyword: str


@app.post("/api/keyword/bid-estimate")
def keyword_bid_estimate(req: BidEstimateRequest, current_user: dict = Depends(get_current_user)):
    """파워링크 1~5위 평균 노출 입찰가(+ 한 달 예상 실적) + 최소 노출가 (네이버 검색광고 공식 추정, 인증 필수).
    데이터 없음/실패 시 data={} — 프론트는 신규 표를 렌더하지 않음(기존 화면 유지)."""
    try:
        kw = (req.keyword or "").strip()[:100]
        if not kw:
            return {"success": False, "detail": "키워드를 입력해주세요."}
        now = time.time()
        with _bid_cache_lock:
            hit = _bid_cache.get(kw)
            if hit and now - hit[1] < hit[2]:
                return {"success": True, "data": hit[0], "cached": True}
        from naver_crawler import bid_performance_known, get_bid_estimates
        data = get_bid_estimates(kw)
        if data:  # 성공한 결과만 캐시 — 실패는 다음 요청에서 재시도
            with _bid_cache_lock:
                if len(_bid_cache) > 300:
                    _bid_cache.clear()
                _bid_cache[kw] = (data, now, 3600 if bid_performance_known(data) else 300)
        return {"success": True, "data": data}
    except Exception as e:
        logger.error(f"입찰가 추정 조회 실패: {e}")
        return {"success": False, "detail": "입찰가 추정 조회 중 오류가 발생했습니다."}


class ProposalSearchTrendRequest(BaseModel):
    keyword: str


@app.post("/api/keyword/search-trend")
def proposal_search_trend(req: ProposalSearchTrendRequest, current_user: dict = Depends(get_current_user)):
    keyword = req.keyword.strip()
    if not 1 <= len(keyword) <= 100 or not keyword.isprintable():
        raise HTTPException(status_code=400, detail="키워드를 1~100자로 입력해 주세요.")
    return {"success": True, "data": get_proposal_search_trend(keyword)}


@app.post("/api/keyword/search-trend-monthly")
def proposal_search_months(req: ProposalSearchTrendRequest, current_user: dict = Depends(get_current_user)):
    keyword = req.keyword.strip()
    if not 1 <= len(keyword) <= 100 or not keyword.isprintable():
        raise HTTPException(status_code=400, detail="키워드를 1~100자로 입력해 주세요.")
    return {"success": True, "data": get_proposal_search_months(keyword)}


@app.post("/api/keyword/shopping-market")
def proposal_shopping_market(req: ProposalSearchTrendRequest, current_user: dict = Depends(get_current_user)):
    """제안서 4쪽 상위 쇼핑 상품 시장 요약 — 사내 수집분만 읽는다(외부 검색 · 수집 요청 0회).
    수집분이 없으면 data=None(「상품 0개」가 아님). 숫자만 내보낸다."""
    keyword = req.keyword.strip()
    if not 1 <= len(keyword) <= 100 or not keyword.isprintable():
        raise HTTPException(status_code=400, detail="키워드를 1~100자로 입력해 주세요.")
    return {"success": True, "data": read_shopping_market(keyword)}


class ProposalBuyersRequest(BaseModel):
    keyword: str
    category: str


@app.post("/api/keyword/shopping-buyers")
def proposal_shopping_buyers(req: ProposalBuyersRequest, current_user: dict = Depends(get_current_user)):
    """메타 광고 제안서 1쪽 — 그 키워드로 네이버 쇼핑 상품을 눌러 본 사람의 성별 · 연령 비중(지난달).
    자료가 없으면 data=None. limited 는 「오늘 조회 한도를 다 써서 못 받음」 — 자료가 없는 것과 가른다."""
    keyword = req.keyword.strip()
    if not 1 <= len(keyword) <= 100 or not keyword.isprintable():
        raise HTTPException(status_code=400, detail="키워드를 1~100자로 입력해 주세요.")
    if req.category not in CATEGORY_MAP:
        raise HTTPException(status_code=400, detail="상품 분류를 다시 골라 주세요.")
    data = get_proposal_shopping_buyers(keyword, req.category)
    # 성별 · 연령 가운데 한쪽만 받은 때도 한도 때문인지 알린다.
    whole = bool(data and data["gender"] and data["ages"])
    return {"success": True, "data": data, "limited": not whole and datalab_quota_exhausted()}


@app.post("/api/keyword/volume")
def keyword_volume(keywords: List[str], current_user: dict = Depends(get_current_user)):
    """키워드 검색량 조회 (인증 필수)"""
    try:
        # 키워드 길이 제한 (100자 초과 방지)
        keywords = [k[:100] for k in keywords[:20] if k and k.strip()]
        if not keywords:
            return {"success": False, "detail": "유효한 키워드를 입력해주세요."}
        data = get_keyword_volume(keywords)
        return {"success": True, "data": data}
    except Exception as e:
        logger.error(f"키워드 볼륨 조회 실패: {e}")
        raise HTTPException(status_code=500, detail="키워드 볼륨 조회 중 오류가 발생했습니다.")


# ==================== 순위 저장소 통합(브리지) API ====================
# 두 축(tracked_products / clients)을 잇는 링크만 다룬다. 기존 순위 조회 경로는
# 아직 아무것도 바꾸지 않는다 — 조회 통합은 전산① portal-summary 를 지나므로
# 사전 통지 후 별도 단계로 진행한다.

@app.get("/api/rank-link/preview")
def rank_link_preview(limit: int = 20, current_user: dict = Depends(require_role(UserRole.ADMIN))):
    """무엇이 연결될지 먼저 본다(읽기 전용). 적용 전 확인용."""
    return rank_link.preview_backfill(limit=max(1, min(200, limit)))


@app.post("/api/rank-link/apply")
def rank_link_apply(current_user: dict = Depends(require_role(UserRole.ADMIN))):
    """미리보기와 같은 규칙으로 링크를 기록한다(멱등 — 여러 번 눌러도 안전)."""
    return rank_link.apply_backfill(linked_by=current_user.get("id") or 0)


@app.get("/api/rank-link/stats")
def rank_link_stats(current_user: dict = Depends(require_role(UserRole.ADMIN))):
    """현황 — 얼마나 이어졌고 얼마가 남았는지."""
    return rank_link.link_stats()


@app.get("/api/rank-link/client/{client_id}")
def rank_link_by_client(client_id: int, current_user: dict = Depends(get_current_user)):
    """업체에 이어진 추적 상품 목록."""
    return {"success": True, "links": rank_link.get_links_for_client(client_id)}


# ==================== 알림톡 API ====================

# --- 알림 설정 조회 ---
@app.get("/api/notify/settings")
def get_notify_settings(current_user: dict = Depends(require_role(UserRole.ADMIN))):
    """현재 알림 설정 조회 (인증 필수)"""
    settings = get_notification_settings()
    return {
        "success": True,
        "data": {
            **settings,
            "solapi_configured": is_solapi_configured(),
        }
    }


# --- 알림 설정 변경 ---
@app.put("/api/notify/settings")
def update_notify_settings(req: NotificationSettingsRequest, current_user: dict = Depends(require_role(UserRole.ADMIN))):
    """알림 설정 변경 (admin 전용)"""
    try:
        settings = update_notification_settings(
            notify_enabled=req.notify_enabled,
            receiver_phone=req.receiver_phone,
            report_time=req.report_time
        )

        # 리포트 시간이 변경되면 스케줄러도 업데이트
        if req.report_time:
            try:
                parts = req.report_time.split(":")
                hour = int(parts[0])
                minute = int(parts[1]) if len(parts) > 1 else 0
                if 0 <= hour <= 23 and 0 <= minute <= 59:
                    reschedule_report(hour, minute)
                else:
                    raise ValueError(f"유효하지 않은 시간: {req.report_time}")
            except (ValueError, IndexError) as e:
                logger.error(f"리포트 시간 파싱 실패: {req.report_time} - {e}")

        return {"success": True, "data": settings}
    except Exception as e:
        logger.error(f"설정 변경 실패: {e}")
        raise HTTPException(status_code=500, detail="설정 변경 중 오류가 발생했습니다.")


# ==================== 보고서 내보내기 API ====================

class ReportExportRequest(BaseModel):
    format: str = "json"  # json | csv
    date_range: int = 30  # 최근 N일

@app.post("/api/report/export")
def export_report(req: ReportExportRequest, current_user: dict = Depends(get_current_user)):
    """순위 데이터 보고서 내보내기 (유저별 격리)"""
    try:
        products = get_all_tracked_products(user_id=current_user["id"], is_admin=_is_admin(current_user))
        report_data = []

        for p in products:
            keywords = get_keywords_for_product(p["id"])
            for kw in keywords:
                history = get_ranking_history(kw["id"], days=req.date_range)
                report_data.append({
                    "product_name": p.get("product_name", ""),
                    "store_name": p.get("store_name", ""),
                    "keyword": kw["keyword"],
                    "latest_rank": kw.get("latest_rank"),
                    "history_count": len(history),
                    "history": history,
                })

        if req.format == "csv":
            import csv, io
            output = io.StringIO()
            writer = csv.writer(output)
            writer.writerow(["상품명", "스토어", "키워드", "순위", "페이지", "체크타입", "체크일시"])
            for item in report_data:
                for h in item["history"]:
                    writer.writerow([
                        item["product_name"], item["store_name"], item["keyword"],
                        h.get("rank_position", ""), h.get("page_number", ""),
                        h.get("check_type", ""), h.get("checked_at", ""),
                    ])
            return {
                "success": True,
                "data": {"format": "csv", "content": output.getvalue(),
                         "generated_at": datetime.now().isoformat()}
            }

        return {
            "success": True,
            "data": {"format": "json", "items": report_data,
                     "total_products": len(products),
                     "total_keywords": len(report_data),
                     "generated_at": datetime.now().isoformat()}
        }
    except Exception as e:
        logger.error(f"보고서 생성 실패: {e}")
        raise HTTPException(status_code=500, detail="보고서 생성 중 오류가 발생했습니다.")


# ==================== SEO 종합 진단 API ====================

class DetailPageAnalysisRequest(BaseModel):
    html: str
    product_url: Optional[str] = ""

@app.post("/api/seo/detail-page")
def detail_page_analyze(req: DetailPageAnalysisRequest, current_user: dict = Depends(get_current_user)):
    """상세페이지 품질 분석 (인증 필수)"""
    try:
        from naver_crawler import analyze_detail_page

        html = (req.html or "").strip()
        if not html or len(html) < 100:
            return {
                "success": False,
                "detail": "HTML 내용이 비어있거나 너무 짧습니다. 상세페이지의 HTML 전체를 업로드해주세요."
            }

        # HTML 용량 상한(10MB)
        if len(html) > 10 * 1024 * 1024:
            return {
                "success": False,
                "detail": "HTML 용량이 너무 큽니다 (최대 10MB)."
            }

        result = analyze_detail_page(html, req.product_url or "")
        if not result.get("success"):
            return {"success": False, "detail": result.get("error", "분석 실패")}

        return {
            "success": True,
            "data": {
                "metrics": result["metrics"],
                "scores": result["scores"],
                "suggestions": result["suggestions"],
                "reviewData": result.get("reviewData"),
                # 표시용 스토어/상호명 — 보고서 표지의 슬러그 오표기 방지(2026-07-27)
                "storeInfo": result.get("storeInfo") or {"name": "", "source": ""},
                # 판매자 태그 — 키워드 적합도 판정용(2026-11-16 가산)
                "sellerTags": result.get("sellerTags") or [],
                # 스토어 관심고객수(알림받기 수) · 상품명 — 맞춤제안서용(2026-12-14 가산 · 화면은 이 칸을 읽지 않는다)
                "storeFans": result.get("storeFans"),
                "productName": result.get("productName") or "",
            }
        }
    except Exception as e:
        logger.error(f"상세페이지 분석 오류: {e}")
        raise HTTPException(status_code=500, detail="상세페이지 분석 중 오류가 발생했습니다.")


class SeoAnalysisRequest(BaseModel):
    product_url: str
    keyword: str
    # 프론트엔드에서 메인 분석 데이터를 전달받아 중복 API 호출 방지
    cached_rank: Optional[int] = None
    cached_product_name: Optional[str] = None
    cached_competitors: Optional[list] = None
    cached_product_info: Optional[dict] = None
    cached_total_volume: Optional[int] = None
    cached_review_count: Optional[int] = None   # HTML 실측 리뷰수(있으면 순위 추정 대신 최우선 사용)
    cached_rating: Optional[float] = None        # HTML 실측 평점
    # --- 플레이스(지역 검색) 업종 전용 (기본 shopping 유지 → 기존 요청·응답 무영향) ---
    vertical: Optional[str] = "shopping"         # "place" 면 아래 플레이스 어댑터로 분기
    place_html: Optional[str] = None             # 직원 브라우저 캡처 검색결과 HTML(순위·경쟁사)
    target_doc_id: Optional[str] = None          # 내 업체 플레이스 doc-id(순위 매칭)
    target_name: Optional[str] = None            # 내 업체명(doc-id 없을 때 매칭 폴백)
    region: Optional[str] = None                 # 지역(동/구/시) — 업체 식별키·표시용
    place: Optional[Dict[str, Any]] = None       # 담당자 보완 지표(저장수·예약·사진·소식 등)
    industry: Optional[str] = None               # 오프라인 업종 라벨 — 소상공인365 상권 매칭용(선택)


def _place_business_key(req: "SeoAnalysisRequest", region: str = "") -> str:
    """업체 식별키 — doc_id 우선, 없으면 정규화한 업체명+지역(캡처마다 안정적)."""
    if req.target_doc_id:
        return f"doc:{req.target_doc_id}"
    name = place_crawler._norm(req.target_name or "")
    reg = place_crawler._norm(region or req.region or "")
    return f"nm:{name}|{reg}" if name else ""


# ==================== 플레이스 분석 — 시장·상권·기회 블록 ====================
# 대표 지시(2026-08-11): 「스토어 분석 자료와 대등할 정도로」.
# 종전 플레이스 보고서는 **붙여넣은 캡처 한 장**에서 뽑은 것만 담았다(4카드). 검색량·상권은
# 맞춤제안서 경로(`place_proposal_enrich`)에만 붙어 있어 분석 화면에서는 한 줄도 안 나왔다.
# 여기서 같은 원천을 분석 화면에도 연결한다 — **가진 데이터를 옮겨 붙이는 것**이 대부분이고,
# 없는 값은 만들지 않는다(전부 None/[] → 화면이 그 카드만 생략).
#
# ⚠️ 어느 한 조각이 실패해도 분석 자체는 성립해야 한다 → 조각마다 try/except.

def _pl_norm_kw(s) -> str:
    """키워드 비교용 정규화 — 공백 제거 + 대문자(검색광고 응답 표기 흡수)."""
    return "".join(str(s or "").split()).upper()


def _place_related_keywords(region: str, base_kw: str, combined_kw: str,
                            tracked_rows=None, limit: int = 12):
    """연관 키워드 — 씨앗(지역 뗀 원 키워드)의 검색광고 연관 목록에서 고르고,
    지역을 결합한 형태와 그 검색량을 함께 돌려준다.

    반환: [{keyword, volume, compIdx, combined, combinedVolume, rank, state}]
      · keyword        : 원 키워드('스포츠마사지')
      · volume         : 그 원 키워드 월 검색량(광역 수요)
      · combined       : 지역 결합형('조원동 스포츠마사지') — 실제 공략 키워드
      · combinedVolume : 결합형 검색량(상위 N개만 조회 — 호출 수 절약)
      · rank/state     : 이 업체가 이미 추적 중이면 최신 순위(추가 호출 없음)

    ⚠️ 검색량은 **씨앗을 품은 키워드만** 남긴다 — keywordstool 은 연관성이 옅은 것도
       섞어 주는데, 사장님께 「이 키워드를 공략하세요」로 나가는 자리라 관련 없는 게
       끼면 신뢰가 깎인다. 판단 못 하면 넣지 않는 쪽.
    """
    out = []
    try:
        from naver_crawler import get_keyword_ideas, get_keyword_volume as _kw_vol
    except Exception:
        return out

    seed = (base_kw or "").strip()
    if not seed:
        return out
    seed_n = _pl_norm_kw(seed)
    comb_n = _pl_norm_kw(combined_kw)

    try:
        ideas = get_keyword_ideas(seed, limit=200) or []
    except Exception as e:
        logger.warning(f"[place-market] 연관 키워드 조회 실패(무시): {e}")
        return out

    cand = []
    for it in ideas:
        kw = (it.get("keyword") or "").strip()
        kn = _pl_norm_kw(kw)
        if not kn or kn == seed_n or kn == comb_n:
            continue
        if seed_n not in kn:          # 씨앗을 품지 않으면 연관도 판단 불가 → 제외
            continue
        vol = _pe_int(it.get("monthlyPcQcCnt")) + _pe_int(it.get("monthlyMobileQcCnt"))
        cand.append({"keyword": kw, "volume": (vol or None), "compIdx": it.get("compIdx") or ""})
    cand.sort(key=lambda x: (x["volume"] or 0), reverse=True)
    cand = cand[: max(1, int(limit))]
    if not cand:
        return out

    # 지역 결합형 — 이미 지역이 들어있으면 그대로(중복 방지, 추적 등록 규칙과 동일)
    for c in cand:
        c["combined"] = _combine_region_keyword(region, c["keyword"])
        c["combinedVolume"] = None

    # 결합형 검색량 — **전 후보를 조회한다**(keywordstool 은 hintKeywords 5개가 상한이라 5개씩 나눠서).
    # ⚠️ 2026-08-11 실측: 상위 5개만 조회하면 나머지는 결합 검색량이 비어, 아래 황금 키워드가
    #    **광역 검색량**(예 '마사지건' 17,150)을 「조원동 마사지건」의 수요인 것처럼 표시했다.
    #    지역 결합 수요가 실제로 있는지는 결합형을 직접 물어봐야만 알 수 있다.
    try:
        need = [c for c in cand if _pl_norm_kw(c["combined"]) != _pl_norm_kw(c["keyword"])]
        if need:
            vmap = {}
            for i in range(0, len(need), 5):
                chunk = need[i:i + 5]
                for vr in (_kw_vol([c["combined"] for c in chunk]) or []):
                    vmap[_pl_norm_kw(vr.get("keyword"))] = vr
            for c in need:
                vr = vmap.get(_pl_norm_kw(c["combined"]))
                if vr:
                    pc, mo = vr.get("monthlyPcQcCnt"), vr.get("monthlyMobileQcCnt")
                    if pc is not None or mo is not None:
                        c["combinedVolume"] = (_pe_int(pc) + _pe_int(mo)) or None
        else:
            # 지역이 없거나 이미 포함돼 결합형이 원형과 같은 경우 — 원 검색량이 곧 결합 검색량
            for c in cand:
                c["combinedVolume"] = c["volume"]
    except Exception as e:
        logger.warning(f"[place-market] 결합 키워드 검색량 조회 실패(무시): {e}")

    # 이미 추적 중인 키워드면 최신 순위를 붙인다(추가 호출 0).
    rmap = {}
    for t in (tracked_rows or []):
        kn = _pl_norm_kw(t.get("keyword"))
        if kn:
            rmap[kn] = t
    for c in cand:
        hit = rmap.get(_pl_norm_kw(c["combined"])) or rmap.get(_pl_norm_kw(c["keyword"]))
        c["rank"] = (hit or {}).get("rank")
        c["state"] = (hit or {}).get("state") or ""
    return cand


# 검색광고가 돌려주는 최저 표기 = PC 10 + 모바일 10 = 20 («10 미만»을 10으로 반올림).
# 즉 결합 검색량 20 은 「그 지역에서 실제로 검색되지 않는다」는 뜻이다.
PLACE_MIN_LOCAL_VOLUME = 20


def _place_golden_keywords(related, limit: int = 6):
    """지역 황금 키워드 — **지역 결합 검색량이 실제로 확인된** 키워드 중 아직 순위가 없는 것.

    새로 부르는 API 없음(연관 키워드 결과 재가공).
    ⚠️ 2026-08-11 실측 사고: 종전엔 결합 검색량이 없으면 **광역 검색량으로 폴백**했다.
       그래서 「조원동 마사지건 17,150회」처럼, 실제로는 그 동네에서 아무도 안 찾는
       상품 키워드가 1순위 공략 대상으로 나갔다(마사지 기계를 사려는 검색이지
       안마원을 찾는 검색이 아니다). → **결합 검색량이 있고 최저 구간을 넘는 것만** 남긴다.
       판단할 근거가 없으면 넣지 않는다 — 사장님께 나가는 자리다.
    순위를 이미 잡고 있는 키워드는 「지킬 것」이지 「팔 것」이 아니므로 뺀다."""
    rows = []
    for c in (related or []):
        if c.get("rank"):                      # 이미 노출 중 → 공략 대상 아님
            continue
        vol = c.get("combinedVolume")
        if not vol or vol <= PLACE_MIN_LOCAL_VOLUME:
            continue
        rows.append({
            "keyword": c.get("combined") or c.get("keyword"),
            "baseKeyword": c.get("keyword"),
            "volume": vol,                      # 지역 결합 검색량(실측)
            "baseVolume": c.get("volume"),      # 참고 — 지역을 뗀 전체 시장
            "compIdx": c.get("compIdx") or "",
            "state": c.get("state") or "미확인",
            # 경쟁 정도가 낮을수록 먼저 — 같은 검색량이면 뚫기 쉬운 쪽
            "priority": ("우선 공략" if (c.get("compIdx") or "") in ("낮음", "중간") else "장기"),
        })
    rows.sort(key=lambda x: x["volume"], reverse=True)
    return rows[: max(1, int(limit))]


def _place_review_gap(place_in, competitors):
    """리뷰 현황 — 내 실측 vs 상위권 중앙값. 값이 없으면 그 축을 통째로 뺀다(가짜 0 금지)."""
    def _med(vals):
        v = sorted([x for x in vals if isinstance(x, (int, float))])
        if not v:
            return None
        n = len(v)
        return v[n // 2] if n % 2 else int((v[n // 2 - 1] + v[n // 2]) / 2)

    top = [c for c in (competitors or []) if c.get("rank")][:5]
    out = {}
    for key, field in (("visitor", "visitor_reviews"), ("blog", "blog_reviews")):
        mine = place_in.get(field)
        med = _med([c.get(field) for c in top])
        if mine is None and med is None:
            continue
        out[key] = {"mine": mine, "topMedian": med,
                    "gap": ((mine - med) if (mine is not None and med is not None) else None)}
    if place_in.get("saves") is not None:
        out["saves"] = {"mine": place_in.get("saves"), "topMedian": None, "gap": None}
    out["topCount"] = len(top)
    return out or None


def _place_improve_plan(scores: dict, weights: dict, labels: dict, metric_source: dict):
    """노출 개선 시뮬레이션 + 90일 로드맵 — **외부 호출 0, 가진 점수만으로 계산**.

    가중 점수(합 1.00)를 그대로 역산한다: 낮은 지표를 목표선까지 올리면 총점이 얼마가 되는지.
    ⚠️ 「몇 위가 된다」고 쓰지 않는다 — 순위는 경쟁·거리·알고리즘에 좌우되므로 **관리 목표**로만
       표기한다(플레이스 화면 하단 고지와 같은 원칙). 단계별 문구도 「기대」로 맞춘다.

    반환: {"steps":[{label, total, delta, focus[]}], "roadmap":[{phase, title, items[]}]}
          점수가 없으면 {}.
    """
    if not scores or not weights:
        return {}

    keys = [k for k in weights.keys() if k != "total"]
    cur = {k: int(scores.get(k) or 0) for k in keys}
    base_total = int(scores.get("total") or 0)

    def _total(vals):
        return int(round(sum(vals.get(k, 0) * weights.get(k, 0) for k in keys)))

    # 올릴 여지가 큰 순서 = (목표선 - 현재) × 가중치. 값이 아예 없는 지표(default)는
    # 「올린다」가 아니라 「채운다」라 우선순위를 더 높게 본다(빈 칸이 곧 손실이므로).
    TARGET = 75
    gaps = []
    for k in keys:
        gap = max(0, TARGET - cur[k])
        if gap <= 0:
            continue
        w = weights.get(k, 0)
        unknown = (metric_source or {}).get(k) == "default"
        gaps.append({"key": k, "label": labels.get(k, k), "gain": gap * w,
                     "gap": gap, "unknown": unknown})
    gaps.sort(key=lambda x: (x["gain"], x["unknown"]), reverse=True)
    if not gaps:
        return {}

    steps = [{"label": "지금", "total": base_total, "delta": 0, "focus": []}]
    vals = dict(cur)
    for n in (2, 4):
        picked = gaps[:n]
        if not picked:
            break
        for g in picked:
            vals[g["key"]] = max(vals[g["key"]], TARGET)
        t = _total(vals)
        steps.append({
            "label": ("상위 2개 지표 보강 시" if n == 2 else "상위 4개 지표 보강 시"),
            "total": t, "delta": t - base_total,
            "focus": [g["label"] for g in picked],
        })
    # 개선 여지가 사실상 없으면(총점 변화 0) 시뮬레이션을 만들지 않는다.
    if len(steps) < 2 or steps[-1]["total"] <= base_total:
        return {}

    # 90일 로드맵 — 지표 격차에서 자동 생성. 조치 문구는 지표별 고정 매핑(추측 금지).
    ACTION = {
        "visitor_review": "방문 고객 영수증 리뷰 요청 동선 만들기(테이블·카운터 안내)",
        "blog_review":    "지역 블로그 체험단으로 블로그 리뷰 확보",
        "save":           "저장(즐겨찾기) 유도 이벤트 — 저장 시 소액 혜택",
        "photo":          "메뉴·내부·외부 사진 보강(대표 사진 교체 포함)",
        "booking":        "예약·톡톡·주문 중 가능한 채널 연결",
        "activity":       "소식(공지·이벤트) 주 1회 발행",
        "info":           "업체정보 100% 채우기(영업시간·편의시설·설명)",
        "relevance":      "대표키워드 등록·업체명 정비(지역+업종어 포함 여부 점검)",
        "review_keyword": "리뷰 키워드 결 맞추기 — 받고 싶은 키워드를 안내 문구에 반영",
        "rank":           "상위 노출 키워드 확대(황금 키워드부터 순위 추적 등록)",
    }
    PHASES = [("즉시 (2주)", gaps[0:2]), ("1개월", gaps[2:4]), ("3개월", gaps[4:6])]
    roadmap = []
    for title, group in PHASES:
        items = [ACTION.get(g["key"]) or (g["label"] + " 보강") for g in group if g]
        if items:
            roadmap.append({"phase": title, "items": items})
    return {"steps": steps, "roadmap": roadmap, "target": TARGET}


def _place_market_block(region: str, base_kw: str, combined_kw: str, industry: str,
                        biz_name: str, business_key: str, place_in: dict, competitors: list):
    """분석 화면에 실을 시장·상권·기회 데이터 묶음.

    ⚠️ 전부 **이미 서버에 있는 원천**이다 — 새로 만든 외부 연동은 없다(검색광고·소상공인365·
       추적 기록). 어느 조각이 비어도 화면은 그 카드만 생략한다."""
    market = {
        "keyword": combined_kw,
        "baseKeyword": base_kw,
        "volume": None, "baseVolume": None, "compIdx": None, "adDepth": None,
        "sbiz": None, "sbizReason": None, "related": [], "golden": [], "reviewGap": None, "trend": None,
    }

    # ① 검색량 — 지역 키워드 + 지역 뗀 원 키워드를 **한 호출로** 함께(제안서와 동일 규칙).
    #    지역 키워드는 실제 검색량이 매우 작아(실측 '구로동 고기' 20회/월) 그 숫자만 내밀면
    #    설득이 안 된다 → 원 키워드(광역 수요)를 병기한다.
    try:
        from naver_crawler import get_keyword_volume as _kw_vol
        ask = [combined_kw] + ([base_kw] if _pl_norm_kw(base_kw) != _pl_norm_kw(combined_kw) else [])
        vmap = {}
        for vr in (_kw_vol(ask) or []):
            vmap[_pl_norm_kw(vr.get("keyword"))] = vr

        def _sum(vr):
            pc, mo = (vr or {}).get("monthlyPcQcCnt"), (vr or {}).get("monthlyMobileQcCnt")
            return (_pe_int(pc) + _pe_int(mo)) if (pc is not None or mo is not None) else None

        v0 = vmap.get(_pl_norm_kw(combined_kw)) or {}
        market["volume"] = _sum(v0)
        market["compIdx"] = v0.get("compIdx") or None
        # plAvgDepth = 검색광고(파워링크) 월평균 노출 광고 **개수**. 플레이스 순위와 다른 축이라
        # 화면에서 그 사실을 명시한다(2026-08-05 「광고 노출 깊이」 오독 교훈).
        market["adDepth"] = v0.get("plAvgDepth")
        if len(ask) > 1:
            market["baseVolume"] = _sum(vmap.get(_pl_norm_kw(base_kw)))
    except Exception as e:
        logger.warning(f"[place-market] 검색량 조회 실패(무시): {e}")

    # ② 동네 상권(소상공인365) — 키 미설정·행정동 매칭 실패·API 파손 시 None.
    #    ⚠️ 없으면 화면에서 카드가 조용히 빠지는데, 그러면 직원은 「고장인지 데이터가
    #       없는 건지」를 구분할 방법이 없다. 생략 사유를 함께 내려 화면이 한 줄 적게 한다.
    try:
        from sbiz365 import get_place_sbiz
        if region and industry:
            _sb_reason = {}
            market["sbiz"] = get_place_sbiz(region, industry, hint=f"{biz_name} {base_kw}",
                                            biz_name=biz_name, reason=_sb_reason)
            if market["sbiz"] is None:
                market["sbizReason"] = _sb_reason.get("code") or "no-stats"
        else:
            market["sbizReason"] = "no-industry" if region else "no-region"
    except Exception as e:
        logger.warning(f"[place-market] 상권 조회 실패(무시): {e}")
        market["sbizReason"] = "error"

    # ③ 연관·황금 키워드 — 이 업체가 이미 추적 중인 키워드는 순위를 붙여 「지킬 것/팔 것」을 가른다.
    tracked = []
    try:
        from database import get_place_tracked_keywords
        if business_key:
            tracked = get_place_tracked_keywords(business_key) or []
    except Exception as e:
        logger.warning(f"[place-market] 추적 키워드 조회 실패(무시): {e}")
    try:
        market["related"] = _place_related_keywords(region, base_kw, combined_kw, tracked_rows=tracked)
        market["golden"] = _place_golden_keywords(market["related"])
    except Exception as e:
        logger.warning(f"[place-market] 연관 키워드 구성 실패(무시): {e}")

    # ④ 리뷰 현황 — 캡처 실측 + 상위권 중앙값 격차(추가 호출 0).
    try:
        market["reviewGap"] = _place_review_gap(place_in or {}, competitors or [])
    except Exception as e:
        logger.warning(f"[place-market] 리뷰 비교 구성 실패(무시): {e}")

    # ⑤ 검색 수요 추이(데이터랩 통합검색어 트렌드) — 성수기·요일·성별/연령.
    #    ⚠️ 씨앗은 **지역을 뗀 원 키워드**를 쓴다. 지역 키워드는 표본이 너무 작아
    #       계절성·요일이 노이즈가 되는데, 성수기·요일 패턴은 업종 단위로 봐야 의미가 있다.
    #       화면에는 무엇을 기준으로 잰 값인지(`trend.keyword`) 그대로 표기한다.
    try:
        from datalab import get_search_trend
        market["trend"] = get_search_trend(base_kw) or None
    except Exception as e:
        logger.warning(f"[place-market] 검색 트렌드 조회 실패(무시): {e}")

    return market


def _place_seo_analyze(req: "SeoAnalysisRequest", current_user: dict = None):
    """플레이스 전용 SEO 진단 — place_crawler 어댑터로 파싱·순위·점수화.
    반환 envelope 를 쇼핑 seo_analyze 와 동일 형태로 맞춰 프론트 리포트 셸을 재사용한다."""
    try:
        parsed = place_crawler.parse_place_search(req.place_html or "")
        place_in = dict(req.place or {})
        # 내 업체 순위(3-state: 노출/미노출/미확인)
        rank_info = place_crawler.find_place_rank(
            parsed,
            target_doc_id=req.target_doc_id,
            target_name=req.target_name or place_in.get("name"),
        )
        if rank_info.get("rank"):
            place_in["rank"] = rank_info["rank"]
        # 캡처에 내 업체가 노출됐으면 방문자·블로그 리뷰를 자동 측정값으로 채움
        # (담당자가 직접 입력한 값이 있으면 그 값을 우선 — 하이브리드).
        _matched = rank_info.get("matched") or {}
        for _mk in ("visitor_reviews", "blog_reviews"):
            if place_in.get(_mk) is None and _matched.get(_mk) is not None:
                place_in[_mk] = _matched.get(_mk)
        # 경쟁사(상위 오가닉·내 업체 제외) — 캡처에서 리뷰 지표만 확보
        competitors = []
        for it in parsed.get("items", []):
            if it.get("is_ad"):
                continue
            if req.target_doc_id and str(it.get("doc_id")) == str(req.target_doc_id):
                continue
            if _matched and it is _matched:   # 이름 매칭된 내 업체도 제외
                continue
            competitors.append({
                "name": it.get("name"),
                "rank": it.get("rank"),
                "visitor_reviews": it.get("visitor_reviews"),
                "blog_reviews": it.get("blog_reviews"),
                "rating": it.get("rating"),
            })
        scored = place_crawler.score_place(place_in, competitors=competitors)
        region = req.region or parsed.get("region") or ""
        business_key = _place_business_key(req, region)
        # ── 무인 추적과 같은 키로 합류(2026-08-11) ──
        # 화면 폼은 target_doc_id 를 보내지 않아 이 키가 **항상 nm:** 이었고, 무인 수집은
        # place_id 가 있으면 항상 doc: 로 저장한다 → 매일 수집이 정상인데도 분석 보고서의
        # 순위 추이·키워드 칩에는 한 점도 안 실렸다(대표 확인 — 「추적은 되는데 보고서에
        # 반영이 안 된다」). 캡처에서 매칭된 doc_id → 추적 레지스트리 ID → 기존 nm: 기록
        # 순으로 키를 승격해 두 세계를 하나로 잇는다(제안서 place_proposal_enrich 와 동일 규칙).
        if business_key and not business_key.startswith("doc:"):
            _doc = str((_matched or {}).get("doc_id") or "").strip()
            if not _doc:
                try:
                    from database import find_place_track_place_id as _find_pid
                    _doc = _find_pid(req.target_name or "", region) or ""
                except Exception:
                    _doc = ""
            if _doc:
                business_key = f"doc:{_doc}"
            else:
                try:
                    from database import resolve_place_business_key as _res_nm
                    business_key = _res_nm(req.target_name or "", region) or business_key
                except Exception:
                    pass

        # ── 캡처 판독 결과(2026-08-11) ──
        # 붙여넣은 HTML 이 아예 안 읽히면 경쟁사 0건·순위 미확인이 되는데, 화면은 그래도
        # 점수를 내줘서 「27점 F」 같은 숫자가 실측처럼 나갔다(대표 보고서 실사례).
        # 판독 실패는 **점수가 낮은 것이 아니라 입력이 빈 것**이므로 화면에 그대로 알린다.
        _items = parsed.get("items", []) or []
        _organic = [it for it in _items if not it.get("is_ad")]
        # ⚠️ 「안 붙여넣은 것」과 「붙여넣었는데 못 읽은 것」은 완전히 다르다(2026-08-12).
        #    캡처는 이제 **선택**이라(순위·리뷰는 무인 추적이 매일 채운다), 안 붙였는데 빨간
        #    경고를 띄우면 정상 사용이 고장처럼 보인다. provided 로 갈라서 경고를 억제한다.
        _provided = bool((req.place_html or "").strip())
        _target_raw = (req.target_name or place_in.get("name") or "").strip()
        _target_nm = _target_raw or "내 업체"
        # 목록은 읽혔는데 내 업체가 없을 때 — 신고 #276(2026-09-23). 종전 문구는 「업체명이 등록명과
        # 같은지 확인」부터 권해서, 이름이 정확히 같은 업체(첫 화면 52곳 밖)를 직원이 이름 문제로 읽었다.
        # ⇒ 비슷한 이름이 목록에 **실제로 있을 때만** 이름 확인을 권하고, 아니면 「첫 N곳 밖」이라고 말한다.
        _near = None
        if _provided and _organic and not _matched:
            try:
                _near = place_crawler.similar_name_candidate(_target_raw, _organic)
            except Exception:
                _near = None
        capture = {
            "provided": _provided,
            "ok": bool(_organic),
            "items": len(_items),
            "organic": len(_organic),
            "matched": bool(_matched),
            "warning": None,
            # ── 2026-09-23 가산(옛 화면은 모르는 칸이라 무시한다) ──
            "near": _near,                              # 비슷한 이름 후보 {name, rank, ratio} 또는 None
            "outside": bool(_provided and _organic and not _matched and not _near),   # 「첫 N곳 밖」 확정
            "total": parsed.get("total"),               # 네이버가 밝힌 전체 업체 수(표시용 · 없으면 None)
        }
        # ⚠️ 붙여넣는 목록은 네이버가 처음 내려 주는 한 묶음(약 50곳)뿐이다 — 스크롤해도 늘지 않는다.
        #    실측(2026-09-23): 무인 추적 49일 노출 663건 중 최대 50위, 51위 이상 0건.
        #    그래서 「아래로 스크롤한 뒤 복사」 안내를 뺐다(효과 없는 수고였다).
        if not _provided:
            pass   # 캡처를 안 붙인 정상 경로 — 경고 없음(순위·리뷰는 지도 순위 추적이 채운다)
        elif not _organic:
            capture["warning"] = (
                "붙여넣은 검색결과에서 업체 목록을 읽지 못했습니다. "
                "네이버 지도 검색결과 목록 화면(업체 상세 화면이 아니라)에서 북마클릿으로 다시 복사해 주세요. "
                "(경쟁사 비교가 비어 점수가 실제보다 낮게 나옵니다 — 순위·리뷰는 지도 순위 추적이 채웁니다)"
            )
        elif _near:
            capture["warning"] = (
                f"목록 {len(_organic)}곳 안에 「{_target_nm}」은(는) 없지만 비슷한 이름 "
                f"「{_near.get('name')}」({_near.get('rank')}위)이 있습니다. 같은 업체라면 업체명을 "
                "네이버 플레이스 등록명과 똑같이 고쳐 다시 돌려 주세요."
            )
        elif not _matched:
            _tot = capture.get("total")
            _scope = (f"전체 {_tot:,}곳 중 " if isinstance(_tot, int) and _tot > len(_organic) else "")
            capture["warning"] = (
                f"이 검색결과 {_scope}첫 {len(_organic)}곳 안에 「{_target_nm}」이(가) 없습니다 — "
                f"이 검색어에서는 {len(_organic)}위 밖입니다. 붙여넣는 목록은 첫 한 묶음만 담겨서 그보다 "
                "뒤 순위는 잴 수 없습니다. 순위를 재려면 이 업체가 첫 화면에 보이는 검색어로 다시 돌려 주세요."
            )

        # ── 지표별 출처(2026-08-11) ──
        # 종전 화면은 지표마다 「측정/보완」을 **하드코딩된 목록**으로 찍었다. 그런데
        # `score_place` 는 값이 없으면 기본값(적합도 50·리뷰키워드 55·업체정보 70…)을 넣으므로,
        # 캡처가 실패해도 그 기본값이 「측정」 배지를 달고 나갔다. → 실제 입력 유무로 판정한다.
        #   measured = 캡처에서 읽음 · input = 담당자가 채움 · default = 값 없음(기본값)
        def _src(key, present, kind):
            return kind if present else "default"

        metric_source = {
            "rank": _src("rank", (rank_info.get("state") == "노출" and rank_info.get("rank")), "measured"),
            "relevance": _src("relevance", place_in.get("relevance") is not None, "measured"),
            "visitor_review": _src("visitor_review", place_in.get("visitor_reviews") is not None, "measured"),
            "blog_review": _src("blog_review", place_in.get("blog_reviews") is not None, "measured"),
            "review_keyword": _src("review_keyword", place_in.get("review_keyword_focus") is not None, "measured"),
            "photo": _src("photo", bool(place_in.get("photos")), "input"),
            "save": _src("save", place_in.get("saves") is not None, "input"),
            "booking": _src("booking", any([place_in.get("has_booking"), place_in.get("has_talk"),
                                            place_in.get("has_order")]), "input"),
            "activity": _src("activity", place_in.get("news_days") is not None, "input"),
            "info": _src("info", place_in.get("info_complete") is not None, "input"),
        }
        # 기본값이 섞인 점수는 「참고」임을 화면이 밝힐 수 있게 개수를 함께 넘긴다.
        default_metrics = [k for k, v in metric_source.items() if v == "default"]

        # ── 시장·상권·기회(2026-08-11 고도화) ──
        base_kw = (req.keyword or "").strip()
        combined_kw = _combine_region_keyword(region, base_kw)
        # 「전체 시장·연관·황금·검색추이」가 쓰는 **지역 뗀 원 키워드**. 사람이 지역을 포함해
        # 적어도('미사동맛집') 이 축이 살아 있어야 한다(2026-08-12). 추적 등록·조회에는 안 쓴다.
        origin_kw = _strip_region_from_keyword(region, base_kw)

        # ⚠️ 분석은 **등록하지 않는다**(2026-08-12 대표 확정 — 스토어 규칙에 통일).
        #    한때 분석·제안서를 뽑으면 추적 키워드가 자동 등록되게 했으나, 스토어는 분석과 등록이
        #    분리돼 있고 그쪽이 기준이다. 추적 등록은 지도 순위 추적 화면에서 관리팀이 명시적으로.
        market = {}
        try:
            market = _place_market_block(
                region=region, base_kw=origin_kw, combined_kw=combined_kw,
                industry=(req.industry or ""), biz_name=(req.target_name or ""),
                business_key=business_key, place_in=place_in, competitors=competitors,
            ) or {}
        except Exception as e:
            logger.warning(f"[플레이스 분석] 시장 블록 생략(무시): {e}")

        # ── 무인 추적 최신 기록(2026-08-11) ──
        # 캡처가 안 읽혀 순위가 「미확인」이어도, 이 업체가 지도 순위 추적에 등록돼 있으면
        # 매일 수집된 최신 순위가 있다. 그 값을 보고서에 함께 싣는다(출처는 화면이 「추적
        # 기록 기준」으로 명시 — 캡처 실측과 섞지 않는다). 키워드 표기가 달라도
        # _place_tracked_rank_lookup(제안서와 동일 규칙)이 흡수한다.
        tracking = None
        try:
            if business_key:
                _t_kw, _t_series = _place_tracked_rank_lookup(
                    business_key, region, base_kw, combined_kw, days=90)
                if _t_series:
                    _t_last = _t_series[-1]
                    tracking = {
                        "keyword": _t_kw,                    # 실제로 잰(등록된) 키워드
                        "rank": _t_last.get("rank"),
                        "state": _t_last.get("state") or "",
                        "date": _t_last.get("date"),
                        "points": len(_t_series),            # 90일 내 기록 일수
                    }
        except Exception as e:
            logger.warning(f"[플레이스 분석] 추적 기록 조회 생략(무시): {e}")

        # 노출 개선 시뮬레이션 · 90일 로드맵 — 가진 점수만 재가공(외부 호출 0).
        improve = {}
        try:
            improve = _place_improve_plan(scored.get("scores") or {}, scored.get("weights") or {},
                                          scored.get("labels") or {}, metric_source) or {}
        except Exception as e:
            logger.warning(f"[플레이스 분석] 개선 계획 생략(무시): {e}")

        # 순위 이력 누적(하루 1점) — 플레이스는 캡처로만 순위가 확보되므로 분석 시점에 저장.
        # 실패해도 분석 응답은 정상 반환(무회귀).
        try:
            if business_key and req.keyword:
                from database import save_place_rank
                save_place_rank(
                    business_key=business_key,
                    keyword=req.keyword,
                    rank_position=rank_info.get("rank"),
                    rank_state=rank_info.get("state") or "",
                    business_name=req.target_name or "",
                    region=region,
                    user_id=(current_user or {}).get("id", 0),
                    # 지표 스냅샷 — 캡처 파싱값(방문자·블로그 리뷰) + 담당자 입력(저장수).
                    # 종전엔 파싱해 놓고 버려서, 제안서가 난수를 실측처럼 찍었다(2026-08-05).
                    visitor_reviews=place_in.get("visitor_reviews"),
                    blog_reviews=place_in.get("blog_reviews"),
                    saves=place_in.get("saves"),
                )
        except Exception as _e:
            logger.warning(f"플레이스 순위 이력 저장 건너뜀: {_e}")

        return {
            "success": True,
            "data": {
                "vertical": "place",
                "keyword": req.keyword,
                "region": region,
                "category": parsed.get("category"),
                "business_key": business_key,
                "business_name": req.target_name or "",
                # 매칭된 플레이스 doc-id — 화면이 「영업 대상으로 저장」 시 지도 링크를 만든다.
                # 종전엔 응답에 없어서 FE 가 없는 키(result.rank_info)를 읽고 항상 빈 값이었다(2026-08-05).
                "place_id": str(_matched.get("doc_id") or req.target_doc_id or ""),
                "rank_state": rank_info.get("state"),
                "rank": rank_info.get("rank"),
                "page": rank_info.get("page"),
                "scores": scored["scores"],
                "weights": scored["weights"],
                "labels": scored.get("labels"),
                "data_quality": scored.get("data_quality"),
                "suggestions": scored.get("suggestions"),
                "competitors": competitors[:5],
                # 캡처 판독 결과 · 지표별 출처 — 기본값을 실측처럼 보이게 하지 않기 위한 축
                "capture": capture,
                "metric_source": metric_source,
                "default_metrics": default_metrics,
                # 시장·상권·기회 — 검색량·소상공인365 상권·연관/황금 키워드·리뷰 격차·검색 트렌드
                "market": market,
                # 지도 순위 추적 최신 기록 — 캡처 미확인이어도 추적 순위를 보고서에 반영
                "tracking": tracking,
                # 노출 개선 시뮬레이션 · 90일 로드맵(계산 — 보장 아님)
                "improve": improve,
                "analyzed_at": datetime.now().isoformat(),
            }
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"플레이스 분석 실패: {e}")
        raise HTTPException(status_code=500, detail="플레이스 분석 중 오류가 발생했습니다.")


@app.get("/api/place/rank-history")
def place_rank_history_api(business: str = "", keyword: str = "", days: int = 30,
                          current_user: dict = Depends(get_current_user)):
    """플레이스 (업체·키워드) 일자별 순위 시계열 — §2 추적 차트용."""
    try:
        from database import get_place_rank_history
        d = min(max(int(days or 30), 7), 365)
        series = get_place_rank_history(business, keyword, days=d)
        return {"success": True, "data": {"business_key": business, "keyword": keyword, "series": series}}
    except Exception as e:
        logger.error(f"플레이스 순위 이력 조회 실패: {e}")
        return {"success": False, "error": "순위 이력 조회 중 오류가 발생했습니다."}


@app.get("/api/place/watch")
def place_watch_api(current_user: dict = Depends(get_current_user)):
    """지도 순위 추적 상태 줄(2026-09-23) — 오늘 잰 곳 · 지난 14일 · 3일째 못 잰 대상 번호.
    건수·대상 번호만 돌려준다(업체명·키워드 없음). 조회 실패면 data=None(= 못 잼 · 0 이 아니다)."""
    try:
        from place_watch import summary as _pw_summary
        return {"success": True, "data": (_pw_summary() or None)}
    except Exception as e:
        logger.warning(f"플레이스 추적 상태 조회 실패(무시): {e}")
        return {"success": True, "data": None}


@app.get("/api/place/keywords")
def place_tracked_keywords_api(business: str = "", current_user: dict = Depends(get_current_user)):
    """플레이스 업체가 추적(분석)한 키워드 + 각 최신 순위/상태 — §2 키워드 칩용."""
    try:
        from database import get_place_tracked_keywords
        kws = get_place_tracked_keywords(business)
        return {"success": True, "data": {"business_key": business, "keywords": kws}}
    except Exception as e:
        logger.error(f"플레이스 추적 키워드 조회 실패: {e}")
        return {"success": False, "error": "추적 키워드 조회 중 오류가 발생했습니다."}


class PlaceProposalEnrichRequest(BaseModel):
    name: str = ""                       # 업체(광고주)명
    region: str = ""                     # 지역(동/구/시)
    keyword: str = ""                    # 대표 키워드(지역 미포함 가능 — 서버가 합성)
    place_id: Optional[str] = None       # 플레이스 ID(있으면 순위 매칭 정확도 ↑)
    industry: str = ""                   # 업종 라벨(선택 — 소상공인365 상권 데이터 매칭용)


def _pe_int(x):
    """검색량 문자열('12,300'·'< 10') → 정수. 실패 시 0."""
    try:
        return int(str(x).replace("<", "").replace(",", "").strip())
    except (ValueError, TypeError):
        return 0


@app.post("/api/place/proposal-enrich")
def place_proposal_enrich(req: PlaceProposalEnrichRequest,
                          current_user: dict = Depends(get_current_user)):
    """맞춤제안서(플레이스) 실데이터 enrich — 검색량·무인 추적 순위·순위 이력·추적 키워드를
    한 번에 반환한다. 스토어 제안서의 directEnrich(검색량·순위·데이터랩)와 같은 취지의 플레이스판.
    ★ 신규 경로 — 전산(①) 소비 계약(portal-summary·seo/analyze 등)과 무접점.
    데이터 없는 필드는 비워서(null/[]) 반환 → 제안서가 예시 수치로 폴백(무회귀)."""
    try:
        from database import get_place_rank_history, get_place_tracked_keywords
        from naver_crawler import get_keyword_volume as _kw_vol

        name = (req.name or "").strip()
        region = (req.region or "").strip()
        base_kw = (req.keyword or "").strip()
        if not base_kw:
            return {"success": False, "error": "키워드가 필요합니다."}

        # 업체 식별키 — doc:{place_id} 우선, 없으면 nm:{정규화명}|{정규화지역}
        # (플레이스 무인 추적 save_place_rank·수동 분석 _place_business_key 와 동일 규칙)
        # ⚠️ 2026-08-05: 제안서 폼은 place_id 를 받지 않는데 무인 수집은 place_id 가 있으면
        #    항상 doc: 키로 저장한다 → nm: 키로만 찾으면 **등록된 업체인데도 순위 이력 0건**.
        #    그래서 place_id 가 없으면 추적 레지스트리에서 업체명(+지역)으로 먼저 찾아본다.
        place_id = (str(req.place_id).strip() if req.place_id else "")
        if not place_id:
            try:
                from database import find_place_track_place_id
                place_id = find_place_track_place_id(name, region) or ""
            except Exception as e:
                logger.warning(f"[proposal-enrich] 추적 ID 조회 실패(무시): {e}")
        if place_id:
            business_key = f"doc:{place_id}"
        else:
            nm = place_crawler._norm(name)
            rg = place_crawler._norm(region)
            business_key = f"nm:{nm}|{rg}" if nm else ""
            # ⚠️ 지역을 어떻게 적었는지가 곧 키라, 두 화면에 다르게 적으면(「서울 성동구 성수동」 vs
            #    「성수동」) 분석해 둔 업체인데도 순위·리뷰가 영영 안 붙는다. 사람이 표기를 맞추게
            #    하는 대신, 실제 저장된 키에서 같은 업체를 찾아 흡수한다(이름이 다르면 매칭 안 함).
            if business_key:
                try:
                    from database import resolve_place_business_key
                    business_key = resolve_place_business_key(name, region) or business_key
                except Exception as e:
                    logger.warning(f"[proposal-enrich] 업체 키 해석 실패(무시): {e}")

        # 지역+키워드 합성(추적·제안서 동일 규칙 — 지역 포함 시 순위 재현성)
        combined_kw = _combine_region_keyword(region, base_kw)
        # 「전체 시장 병기」가 쓰는 지역 뗀 원 키워드 — 제안서 화면은 지역을 이미 합쳐 보내므로
        # 이 축이 없으면 병기가 영영 비어 있다(2026-08-12 실측: '미사동맛집' → 전체 시장 None).
        origin_kw = _strip_region_from_keyword(region, base_kw)

        # ⚠️ 제안서 발행은 **등록하지 않는다**(2026-08-12 대표 확정 — 스토어 규칙에 통일).
        #    이 경로는 사람(영업사원)만 부르는 게 아니라 ①(전산) 공유 대시보드 배치도 매일 부른다.
        #    조회 전용이어야 안전하다(부수효과를 붙이면 기계 호출이 데이터를 만든다).

        # 1) 검색량(검색광고 API) — 실패/미조회 시 null(가짜 0 금지)
        #    ⚠️ 지역 키워드는 검색량이 매우 작다(실측: '구로동 고기' 20회/월). 그 숫자만 내밀면
        #       사장님께 설득력이 없어서, **지역을 뗀 원 키워드**('고기') 검색량을 함께 돌려준다.
        #       화면은 「지역 키워드 n회 · 전체 시장 N회」로 병기한다(대표 확정 2026-08-05).
        #       두 키워드를 한 번의 API 호출로 받으므로 호출 수는 늘지 않는다.
        volume = None
        comp_idx = None
        base_volume = None
        try:
            def _vk(s):
                return "".join(str(s or "").split())
            ask = [combined_kw] + ([origin_kw] if _vk(origin_kw) != _vk(combined_kw) else [])
            vmap0 = {}
            for vr in (_kw_vol(ask) or []):
                vmap0[_vk(vr.get("keyword"))] = vr

            def _sum(vr):
                pc, mo = vr.get("monthlyPcQcCnt"), vr.get("monthlyMobileQcCnt")
                return (_pe_int(pc) + _pe_int(mo)) if (pc is not None or mo is not None) else None

            v0 = vmap0.get(_vk(combined_kw)) or {}
            volume = _sum(v0)
            comp_idx = v0.get("compIdx")
            if len(ask) > 1:
                base_volume = _sum(vmap0.get(_vk(origin_kw)) or {})
        except Exception as e:
            logger.warning(f"[proposal-enrich] 검색량 조회 실패(무시): {e}")

        # 2) 순위 이력(최근 90일) + 최신 순위·상태 (Q3 순위 추이 슬라이드)
        #    출처는 두 가지 — 무인 추적(계약 광고주·관리팀 등록)과 **「플레이스 분석」 수동 분석**.
        #    ⚠️ 제안서는 계약 전 영업 대상 자료라 실제로는 후자가 주 경로다.
        #    ⚠️ 키워드 저장 형태가 두 경로에서 다르다: 수동 분석은 화면에 적은 키워드를 그대로
        #       저장(예: '카페')하는데 여기선 지역을 합성해('성수동 카페') 찾는다 → 영업사원이
        #       두 화면에 다르게 적으면 순위가 있는데도 못 찾는다.
        #    ⚠️ 2026-08-05: 제안서 FE 가 **이미 지역을 합쳐서** keyword 를 보내기 때문에
        #       ('성수동'+'카페' → '성수동 카페') 서버에서 다시 합성해도 같은 문자열이 되어
        #       「원 키워드로 한 번 더」 방어가 한 번도 발동하지 못했다. 지역을 **떼어낸**
        #       형태까지 후보에 넣어야 수동 분석이 저장한 '카페' 를 만난다.
        rank = None
        rank_state = ""
        rank_series = []
        matched_kw = combined_kw
        if business_key:
            # 조회 키 후보 — doc: 키에 기록이 하나도 없으면(등록 직후·수집 전) 수동 분석이
            # 남긴 nm: 키까지 시도한다(키가 달라 이력이 두 세계로 갈리는 마지막 틈 흡수).
            _keys = [business_key]
            if business_key.startswith("doc:"):
                try:
                    from database import resolve_place_business_key as _res_nm
                    _nm = _res_nm(name, region)
                    if _nm and _nm not in _keys:
                        _keys.append(_nm)
                except Exception:
                    pass
            for _bk in _keys:
                # 표기 후보 → 포함 별칭 → 같은 업체 추적 키워드 순의 **단일 조회 규칙**
                # (분석 보고서와 동일 — _place_tracked_rank_lookup 하나만 쓴다).
                _kw, _series = _place_tracked_rank_lookup(_bk, region, base_kw, combined_kw, days=90)
                if _series:
                    business_key = _bk       # 실제로 기록을 가진 키를 이후 조회(지표·키워드 표)에도 사용
                    matched_kw = _kw
                    rank_series = _series
                    break
            if rank_series:
                last = rank_series[-1]
                rank = last.get("rank")
                rank_state = last.get("state") or ""

        # 2-b) 지도 순위 추적 **등록 여부** — 기록이 없을 때 「미등록」과 「등록됐는데 아직 수집 전」을
        #      화면이 구분해 안내하기 위한 신호(제안서 발행은 등록하지 않는다).
        _tracked_registered = False
        try:
            from database import is_place_tracked
            _tracked_registered = is_place_tracked(name, region, place_id)
        except Exception as e:
            logger.warning(f"[proposal-enrich] 추적 등록 여부 조회 생략(무시): {e}")

        # 3) 이 업체가 추적 중인 키워드 전체 + 각 최신 순위·검색량 (지역 황금 키워드 축·실데이터)
        keyword_rows = []
        try:
            tracked = get_place_tracked_keywords(business_key) if business_key else []
            tk = [t.get("keyword") for t in tracked[:8] if t.get("keyword")]
            # 검색광고 API 는 키워드를 공백 없이 정규화해 돌려주므로(예: '구로동 고기' → '구로동고기')
            # 양쪽 다 공백을 지운 형태로 대조해야 매칭된다.
            def _kn(s):
                return "".join(str(s or "").split()).upper()

            vmap = {}
            if tk:
                for vr in (_kw_vol(tk) or []):
                    kn = vr.get("keyword")
                    if kn is not None:
                        vmap[_kn(kn)] = vr
            for t in tracked[:8]:
                kw = t.get("keyword")
                vr = vmap.get(_kn(kw), {}) if kw else {}
                pc, mo = vr.get("monthlyPcQcCnt"), vr.get("monthlyMobileQcCnt")
                vol = (_pe_int(pc) + _pe_int(mo)) if (pc is not None or mo is not None) else None
                keyword_rows.append({
                    "keyword": kw, "volume": vol,
                    "rank": t.get("rank"), "state": t.get("state") or "",
                    "compIdx": vr.get("compIdx"),
                })
        except Exception as e:
            logger.warning(f"[proposal-enrich] 키워드 표 구성 실패(무시): {e}")

        # 3-b) 지표 스냅샷(방문자·블로그 리뷰·저장수) — 「플레이스 분석」이 남긴 실측.
        #      없으면 빈 dict → 제안서가 그 칸을 '—' 로 비운다(예시 숫자 금지).
        place_metrics = {}
        try:
            from database import get_place_latest_metrics
            if business_key:
                place_metrics = get_place_latest_metrics(business_key, matched_kw) or {}
        except Exception as e:
            logger.warning(f"[proposal-enrich] 지표 스냅샷 조회 실패(무시): {e}")

        # 4) 소상공인365 상권 데이터(가산) — 키 미설정·매칭 실패·API 파손 시 None
        #    → 제안서가 상권 슬라이드만 조용히 생략(기존 필드·동작 전부 불변).
        sbiz_block = None
        try:
            from sbiz365 import get_place_sbiz
            # 업체명·키워드를 업종 힌트로 함께 넘긴다 — 드롭다운은 「음식점」처럼 넓은 13종뿐이라
            # 삼겹살집에 백반/한정식 평균이 잡히는 일이 있었다(2026-08-05 실측: 백반 2,970 vs
            # 돼지고기 구이 3,447 만원). 힌트에서 못 읽으면 종전 라벨 경로 그대로.
            sbiz_block = get_place_sbiz(region, req.industry, hint=f"{name} {base_kw}",
                                        biz_name=name)
        except Exception as e:
            logger.warning(f"[proposal-enrich] 상권 데이터 조회 실패(무시): {e}")

        return {"success": True, "data": {
            "connected": True,
            "isPlace": True,
            "sbiz": sbiz_block,        # 상권 블록(소상공인365) — null이면 상권 슬라이드 생략
            "businessKey": business_key,
            "metrics": place_metrics,  # 방문자/블로그 리뷰·저장수 실측(없는 키는 생략 — 가짜 0 금지)
            "keyword": matched_kw,
            "volume": volume,               # 월 검색량(실측) — null=미확인
            "baseKeyword": origin_kw,       # 지역을 뗀 원 키워드('고기')
            "baseVolume": base_volume,      # 그 원 키워드 월 검색량 — null=미확인·지역 없는 입력
            "compIdx": comp_idx,
            "rank": rank,                   # 무인 추적 최신 순위 — null=미추적/미노출
            "rankState": rank_state,        # 노출/미노출/미확인
            "rankSeries": rank_series,      # Q3 순위 추이 [{date,rank,state}]
            # 순위를 실제로 잰 키워드 — 입력과 다를 수 있다(등록 '성사동 칼국수맛집' vs 입력 '칼국수').
            # 다르면 제안서가 「'…' 기준」이라고 밝힌다(무엇을 잰 숫자인지 숨기지 않는다).
            "rankKeyword": (matched_kw if rank_series else None),
            "trackedKeywords": keyword_rows,  # 지역 황금 키워드 축(추적 중 키워드+검색량+순위)
            "hasTracking": bool(rank_series),
            # 지도 순위 추적 **등록 여부**(기록 유무와 다른 질문 — 순위 칸이 빈 이유를 가른다).
            # 제안서 발행은 등록하지 않으므로, 미등록이면 화면이 「관리팀에 등록 요청」을 안내한다.
            "registered": _tracked_registered,
        }}
    except Exception as e:
        logger.error(f"[proposal-enrich] 실패: {e}")
        return {"success": False, "error": "제안서 데이터 조회 중 오류가 발생했습니다."}


# ==================== 플레이스 무인 추적 (v6.7) ====================
# 확장 프로그램(플레이스 순위 추적기)이 매일 자동 수집한 순위를 브리지(로그인된 웹앱)로
# 전달받아 기록한다. 전 경로 신규 /api/place/* — seo/analyze 등 전산(①) 소비 계약과 무접점.

class PlaceTrackCreateRequest(BaseModel):
    business_name: str
    region: str
    keywords: List[str]
    place_id: Optional[str] = None


class PlaceTrackPatchRequest(BaseModel):
    active: bool


class PlaceIngestItem(BaseModel):
    target_id: Optional[int] = None
    keyword: str
    business_name: Optional[str] = None
    region: Optional[str] = None
    place_id: Optional[str] = None       # 수집 중 매칭된 doc_id(있으면 레지스트리 self-heal)
    rank: Optional[int] = None
    state: Optional[str] = None          # 노출/미노출/미확인 — find_place_rank 3-state 어휘
    # 목록 데이터에 함께 실려 오는 리뷰 수(2026-08-12). 못 찾은 회차는 None(가짜 0 금지).
    # 저장수는 목록에 없어 여기로 안 온다 — 담당자 직접 입력이 유일한 출처.
    visitor_reviews: Optional[int] = None
    blog_reviews: Optional[int] = None


class PlaceIngestRequest(BaseModel):
    results: List[PlaceIngestItem]
    ran_at: Optional[str] = None
    source: Optional[str] = None         # 'daily' | 'manual' — 기록용


def _place_registry_business_key(place_id: str, business_name: str, region: str) -> str:
    """레지스트리/배치용 업체 식별키 — _place_business_key 와 동일 공식(단일 조인 키 유지)."""
    if place_id:
        return f"doc:{place_id}"
    name = place_crawler._norm(business_name or "")
    reg = place_crawler._norm(region or "")
    return f"nm:{name}|{reg}" if name else ""


def _place_track_denied(current_user) -> bool:
    """플레이스 순위 추적 편집 권한 — 스토어 순위 추적과 동일 범주(2026-08-04 대표 확정):
    영업사원(viewer)은 열람만 가능(등록·삭제·수집·기록 불가), 관리팀(manager)·관리자는 전체 가능."""
    return (current_user or {}).get("role") == "viewer"


_PLACE_TRACK_DENY_MSG = ("지도 순위 추적 등록·관리는 관리팀만 가능합니다. "
                         "영업 대상 분석은 「📍 플레이스 분석」 탭을 이용해주세요. (쇼핑 순위 추적과 동일 기준)")


def _keyword_lookup_candidates(region: str, base_kw: str, combined_kw: str):
    """순위 이력 조회에 쓸 키워드 후보(순서대로 시도, 중복 제거).

    순위를 저장하는 경로가 둘이고 키워드 표기가 서로 다르다:
      · 무인 추적(계약 광고주) — 등록 시 지역을 합성해 저장('성수동 카페')
      · 「플레이스 분석」 수동 분석(영업 대상) — 화면에 적은 그대로 저장('카페')
    제안서 FE 는 항상 합성형을 보내므로, **지역을 떼어낸 형태**까지 시도해야
    영업 대상의 수동 분석 기록을 만난다. 조회는 정확 일치라 표기가 곧 키다."""
    import re
    cands = [combined_kw, base_kw]
    reg = place_crawler._norm(region or "")
    for kw in (combined_kw, base_kw):
        k = (kw or "").strip()
        if not k or not reg:
            continue
        # '성수동 카페' → '카페' / '성수동카페' → '카페'
        stripped = re.sub(r"^\s*" + re.escape((region or "").strip()) + r"\s*", "", k).strip()
        if stripped and stripped != k:
            cands.append(stripped)
        n = place_crawler._norm(k)
        if n.startswith(reg) and len(n) > len(reg):
            cands.append(n[len(reg):])
    out, seen = [], set()
    for c in cands:
        c = (c or "").strip()
        if c and c not in seen:
            seen.add(c)
            out.append(c)
    return out


# (구 _tracked_keyword_alias 는 _place_tracked_rank_lookup 에 흡수 — 규칙을 두 벌 두지 않는다.
#  포함 판정('칼국수' ⊂ '성사동칼국수맛집' / 한 글자 제외)은 아래 _contains 가 그대로 잇는다.)
def _place_tracked_rank_lookup(business_key: str, region: str, base_kw: str,
                               combined_kw: str, days: int = 90):
    """이 업체의 순위 이력에서 (실제로 잰 키워드, 시계열)을 찾는 **단일 조회 규칙**.

    제안서(place_proposal_enrich)와 분석 보고서(_place_seo_analyze)가 각자 다른 규칙으로
    찾다가 「추적은 매일 잘 도는데 화면엔 안 실리는」 사고가 반복됐다(2026-08-11 대표 확인 —
    팔당원조칼제비: 등록 '미사동 하남맛집' vs 입력 '미사리맛집' → 포함 관계가 아니라
    별칭 폴백까지 전부 빗나가 순위 None). 두 소비자가 이 함수 하나를 지나게 한다.

    순서(좁은 매칭 → 넓은 매칭):
      ① 표기 후보(_keyword_lookup_candidates — 합성형·원형·지역 뗀 형) 정확 일치
      ② 같은 업체가 추적 중인 키워드 — **입력을 품은(포함) 키워드 우선**('칼국수' ⊂
         '성사동칼국수맛집' — 구 _tracked_keyword_alias 규칙 흡수), 같은 급에서는
         **노출 기록이 있는 키워드 우선**(추이가 실제로 그려지는 쪽. 포함 매칭이 여럿일 때
         최근 것이 미노출이라는 이유로 노출 3위 키워드를 제치던 문제를 검증에서 확인).
    ②는 입력과 **다른 키워드**일 수 있으나 business_key 가 이미 같은 업체로 확정된 뒤라
    엉뚱한 업체 자료가 실릴 위험은 없다 — 무엇을 잰 숫자인지는 반환된 키워드(rankKeyword)로
    화면이 그대로 공개한다(「추적에 등록된 '…' 기준」). 못 찾으면 ("", []).
    """
    if not business_key:
        return "", []
    from database import get_place_rank_history, get_place_tracked_keywords

    tried = set()

    def _hist(kw):
        tried.add(kw)
        try:
            return get_place_rank_history(business_key, kw, days=days) or []
        except Exception:
            return []

    # ⚠️ **실측이 있는 기록을 먼저 고른다**(2026-08-12). 분석 자신이 캡처 없이 돌면 그 키워드로
    #    「미확인」 행을 써 두는데, 종전엔 ①이 그 행을 먼저 집고 멈춰서 **무인 추적이 매일 잰
    #    실제 순위에 닿지 못했다**(실측: 팔당원조칼제비 — 추적엔 기록이 있는데 보고서는 미확인).
    #    미확인은 「우리가 안 봤다」일 뿐이라 순위 축의 답이 될 수 없다 → 마지막 폴백으로 내린다.
    def _measured(series):
        return any((p.get("rank") is not None or (p.get("state") or "").strip() == "미노출")
                   for p in (series or []))

    unknown_only = None                     # 미확인만 있는 후보(끝까지 못 찾으면 이거라도)
    for kw_try in _keyword_lookup_candidates(region, base_kw, combined_kw):
        s = _hist(kw_try)
        if not s:
            continue
        if _measured(s):
            return kw_try, s
        if unknown_only is None:
            unknown_only = (kw_try, s)

    # ② 같은 업체의 추적 키워드 — 버킷 순위: 포함+노출 > 포함 > 노출 > 아무거나(각 최근 우선).
    #    한 글자 입력은 포함 판정에서 제외(아무 데나 걸림 — 구 별칭 규칙 유지).
    def _n(s):
        return "".join(str(s or "").split()).upper()

    base_n, comb_n = _n(base_kw), _n(combined_kw)

    def _contains(kn):
        return (len(base_n) >= 2 and base_n in kn) or (bool(comb_n) and len(kn) >= 2 and kn in comb_n)

    try:
        rows = get_place_tracked_keywords(business_key) or []
    except Exception:
        rows = []
    buckets = [None, None, None, None]
    for r in rows[:8]:
        kw = (r.get("keyword") or "").strip()
        if not kw or kw in tried:
            continue
        s = _hist(kw)
        if not s:
            continue
        if not _measured(s):
            if unknown_only is None:
                unknown_only = (kw, s)
            continue               # 미확인만 있는 키워드는 순위 축의 답이 못 된다
        has_rank = any(p.get("rank") for p in s)
        idx = (0 if (_contains(_n(kw)) and has_rank) else
               1 if _contains(_n(kw)) else
               2 if has_rank else 3)
        if buckets[idx] is None:
            buckets[idx] = (kw, s)
        if idx == 0:
            break                      # 최상 버킷은 즉시 확정
    for b in buckets:
        if b:
            return b
    return unknown_only or ("", [])


def _combine_region_keyword(region: str, keyword: str) -> str:
    """추적 키워드는 지역을 포함해야 순위가 재현된다(2026-08-04 스파이크 실측).
    ⚠️ 단 **키워드가 이미 그 동네를 가리키면 붙이지 않는다**(2026-08-11 대표 확정 A안).

    종전 가드는 「지역 문자열이 통째로」 들어있을 때만 걸러서, 지역 '미사동' + 키워드
    '미사리맛집' → **'미사동 미사리맛집'** 이라는 아무도 안 치는 검색어가 만들어졌다
    (직원 신고 — 검색량 0·순위 미포착). '미사동' ⊄ '미사리맛집' 이라 못 걸렀던 것.
    → 지역 **어간**으로 판정한다(`sbiz365._region_stem` — 상권 행정동 검증에 이미 쓰는
      그 규칙을 재사용. 복제하면 두 규칙이 언젠가 어긋난다).
      '미사동' → 어간 '미사' ⊂ '미사리맛집' → 안 붙임.
    ⚠️ 어간 1글자는 오탐 위험('신동'의 '신'이 '신메뉴'에 걸린다)이라 **2글자 이상만** 본다.
    ⚠️ 이 함수가 곧 규칙이다 — 제안서·플레이스 분석·추적 등록·황금 키워드 4경로가 전부
       여기를 지나므로, 화면 미리보기(`PlaceTrackingPage.combinedPreview` 등)를 고칠 때
       **같은 규칙으로** 맞춰야 미리보기가 거짓말을 하지 않는다."""
    kw = (keyword or "").strip()
    reg = (region or "").strip()
    if not reg or not kw:
        return kw
    nk = place_crawler._norm(kw)
    if place_crawler._norm(reg) in nk:          # 지역 표기가 통째로 들어있음
        return kw
    import re as _re
    try:
        from sbiz365 import _region_stem
        base_stem = _region_stem(reg)
    except Exception:                            # 모듈 로드 실패 시에만 종전 동작(붙임)으로 폴백
        base_stem = ""
    # ⚠️ 합성 판정 전용으로 **시/군/구까지 더 뗀다**. 상권용 `_region_stem` 은 동/가/읍/면/리만
    #    떼므로 '하남시' → '하남시' 가 되어 '하남 칼국수' 를 못 알아본다(실측으로 잡은 실패 케이스).
    #    ⚠️ 그렇다고 `_region_stem` 자체를 느슨하게 만들면 **상권 행정동 검증이 헐거워져**
    #       엉뚱한 동네 수치가 붙는다(2026-08-11 조원동 사고). 그래서 여기서만 더 뗀다.
    #    ⚠️ 두 판정은 실패 방향이 다르다: 상권은 느슨하면 **오데이터**(치명적),
    #       합성은 느슨해도 **사용자가 적은 키워드 그대로 조회**(무해) → 여기만 관대해도 안전.
    # ⚠️ 이 줄은 일부러 try 밖에 둔다 — 안에 두면 오타·NameError 가 조용히 폴백돼
    #    「전 케이스가 종전대로 동작」하는 것처럼 보인다(실제로 한 번 겪었다).
    stem = _re.sub(r"(특별자치시|특별자치도|광역시|특별시|[시군구])$", "", base_stem).strip()
    if len(stem) >= 2 and place_crawler._norm(stem) in nk:
        return kw
    return f"{reg} {kw}"


def _strip_region_from_keyword(region: str, keyword: str) -> str:
    """키워드에서 지역을 떼어낸 **원 키워드**('미사동맛집' → '맛집')를 만든다(2026-08-12).

    「전체 시장 검색량 병기」·「연관/황금 키워드」·「검색어트렌드 씨앗」은 전부 *지역을 뗀*
    키워드를 전제로 만들었는데, 종전엔 원 키워드를 **사용자가 적은 값 그대로** 썼다.
    영업사원이 지역을 포함해 적으면(`미사동맛집`) 원 키워드 == 지역 키워드가 되어
      · 전체 시장 검색량이 「—」(같은 키워드라 조회 자체를 안 함)
      · 연관·황금 키워드 0건 → **「기회 발굴」 섹션이 통째로 사라짐**
      · 검색 추이 설명은 「지역을 뗀 업종 키워드 기준」이라 적히는데 실제론 지역 키워드
    가 된다(실측: 팔당원조칼제비 보고서). 지역을 빼는 것뿐이라 못 빼면 원문 그대로 돌려준다.

    ⚠️ 합성(`_combine_region_keyword`)과 **같은 어간 규칙**을 쓴다 — 두 벌이면 언젠가 어긋난다.
    ⚠️ 추적 등록·조회 키에는 쓰지 않는다(등록은 사람이 적은 키워드가 기준).
    """
    kw = (keyword or "").strip()
    reg = (region or "").strip()
    if not kw or not reg:
        return kw
    import re as _re
    # ⚠️ **어간이 아니라 지역 표기 그대로만 뗀다.** 어간('미사동'→'미사')으로 떼면
    #    '미사동맛집' → '동맛집', '미사리맛집' → '리맛집' 처럼 **찌꺼기가 남아** 그 조각으로
    #    검색량·연관을 조회하게 된다(검증에서 잡음 — 오히려 노이즈가 커진다).
    #    정확히 못 떼면 원문을 그대로 둔다 = 종전 동작(무회귀). 어간은 합성 판정 전용.
    #    복합 지역은 토큰으로도 시도한다('하남시 미사동' → '하남시'·'미사동').
    cands = {reg}
    cands.update(reg.split())
    cands = sorted({c for c in cands if len(c) >= 2}, key=len, reverse=True)
    out = kw
    for c in cands:
        if c in out:
            out = out.replace(c, " ")
    out = _re.sub(r"\s+", " ", out).strip()
    # 두 글자 미만만 남으면(‘맛’ 같은 조각) 떼지 않은 것으로 본다 — 조각으로 조회하면 오히려 노이즈.
    return out if len(place_crawler._norm(out)) >= 2 else kw


@app.get("/api/place/track-targets")
def place_track_targets_list(active: int = 0, current_user: dict = Depends(get_current_user)):
    """추적 대상 목록 + 각 (업체·키워드) 최신 순위.
    - 기본(화면): user_id별 격리 — 본인 등록분만, admin/superadmin 전체(스토어 tracked_products 와 동일).
    - active=1(확장 러너 동기화 전용): 전체 활성 대상 — 무인 수집은 추적 PC 세션 권한과 무관하게
      전 직원 등록분을 커버해야 하므로 격리 예외(내부 도구·업체명/키워드만 노출)."""
    try:
        from database import list_place_track_targets, get_place_tracked_keywords
        if active:
            targets = list_place_track_targets(active_only=True)
        else:
            targets = list_place_track_targets(
                active_only=False,
                user_id=(current_user or {}).get("id"),
                is_admin=_is_admin(current_user or {}),
            )
        # 업체별 최신 순위 채움(레지스트리는 소규모라 업체 단위 조회로 충분)
        latest_cache = {}
        from database import get_place_rank_history as _hist
        for t in targets:
            bk = _place_registry_business_key(t["place_id"], t["business_name"], t["region"])
            t["business_key"] = bk
            if not bk:
                t["last"] = None
                continue
            if bk not in latest_cache:
                latest_cache[bk] = {k["keyword"]: k for k in get_place_tracked_keywords(bk)}
            k = latest_cache[bk].get(t["keyword"])
            t["last"] = ({"rank": k["rank"], "state": k["state"], "checked_at": k["checked_at"]}
                         if k else None)
            # 화면 전용 가산(2026-08-11 — 쇼핑 순위 추적과 같은 보드 UI):
            # 최근 7일 시계열(스파크라인)·전일 대비 Δ·연속 미노출 일수.
            # 러너 동기화(active=1)는 목록만 쓰므로 건너뛴다(가벼운 응답 유지).
            if not active:
                try:
                    series = _hist(bk, t["keyword"], days=7) or []
                except Exception:
                    series = []
                t["series"] = series
                delta = None
                if len(series) >= 2:
                    _p, _c = series[-2], series[-1]
                    if _p.get("rank") is not None and _c.get("rank") is not None:
                        delta = _p["rank"] - _c["rank"]     # +N = 상승(숫자 감소)
                t["delta"] = delta
                _ud = 0
                for _pt in reversed(series):
                    if _pt.get("state") == "미노출":
                        _ud += 1
                    else:
                        break
                t["unexposed_days"] = _ud
        return {"success": True, "data": {"targets": targets}}
    except Exception as e:
        logger.error(f"플레이스 추적 목록 조회 실패: {e}")
        return {"success": False, "error": "추적 목록 조회 중 오류가 발생했습니다."}


@app.post("/api/place/track-targets")
def place_track_targets_create(req: PlaceTrackCreateRequest,
                               current_user: dict = Depends(get_current_user)):
    """추적 대상 등록 — (업체 × 키워드) 행 생성. 키워드는 지역 자동 합성(중복 방지)."""
    try:
        if _place_track_denied(current_user):
            return {"success": False, "error": _PLACE_TRACK_DENY_MSG}
        name = (req.business_name or "").strip()
        region = (req.region or "").strip()
        if not name:
            return {"success": False, "error": "업체명을 입력해주세요."}
        if not region:
            return {"success": False, "error": "지역을 입력해주세요. (예: 성수동 — 순위 재현에 필요)"}
        kws = []
        for kw in (req.keywords or []):
            combined = _combine_region_keyword(region, kw)
            if combined and combined not in kws:
                kws.append(combined)
        if not kws:
            return {"success": False, "error": "추적 키워드를 1개 이상 입력해주세요."}
        if len(kws) > 10:
            return {"success": False, "error": "키워드는 업체당 최대 10개까지 등록할 수 있습니다."}
        # place_id 서버 검증(2026-08-11) — 화면 extractPlaceId 의 옛 폴백이 등록 시각
        # (YYYYMMDDHHMM)을 ID 로 오인해 저장한 실사례(흑해·금정산성). 잘못된 ID 는
        # 러너 정확 매칭을 영영 빗나가게 하고 self-heal 도 못 고치므로(빈 값만 채움)
        # 형식이 아니면 저장 전에 거절한다(구버전 화면 방어 — FE 와 이중).
        pid = (req.place_id or "").strip()
        if pid:
            from database import _looks_like_timestamp_place_id
            if (not pid.isdigit()) or len(pid) < 5 or _looks_like_timestamp_place_id(pid):
                return {"success": False,
                        "error": "플레이스 ID 형식이 아닙니다 — 네이버 지도 업체 페이지 주소나 숫자 ID를 넣거나, 비워두면 업체명으로 찾습니다."}
        from database import add_place_track_targets
        added = add_place_track_targets(
            business_name=name, region=region, keywords=kws,
            place_id=pid,
            user_id=(current_user or {}).get("id", 0),
        )
        return {"success": True, "data": {"added": added, "keywords": kws}}
    except Exception as e:
        logger.error(f"플레이스 추적 등록 실패: {e}")
        return {"success": False, "error": "추적 등록 중 오류가 발생했습니다."}


@app.patch("/api/place/track-targets/{target_id}")
def place_track_targets_patch(target_id: int, req: PlaceTrackPatchRequest,
                              current_user: dict = Depends(get_current_user)):
    """추적 대상 활성/일시중지."""
    try:
        if _place_track_denied(current_user):
            return {"success": False, "error": _PLACE_TRACK_DENY_MSG}
        from database import set_place_track_target_active
        ok = set_place_track_target_active(
            target_id, req.active,
            user_id=(current_user or {}).get("id"), is_admin=_is_admin(current_user or {}))
        return {"success": bool(ok)}
    except Exception as e:
        logger.error(f"플레이스 추적 토글 실패: {e}")
        return {"success": False, "error": "변경 중 오류가 발생했습니다."}


@app.delete("/api/place/track-targets/{target_id}")
def place_track_targets_delete(target_id: int, current_user: dict = Depends(get_current_user)):
    """추적 대상 삭제(순위 이력은 보존 — 재등록 시 이어짐)."""
    try:
        if _place_track_denied(current_user):
            return {"success": False, "error": _PLACE_TRACK_DENY_MSG}
        from database import delete_place_track_target
        ok = delete_place_track_target(
            target_id,
            user_id=(current_user or {}).get("id"), is_admin=_is_admin(current_user or {}))
        return {"success": bool(ok)}
    except Exception as e:
        logger.error(f"플레이스 추적 삭제 실패: {e}")
        return {"success": False, "error": "삭제 중 오류가 발생했습니다."}


@app.post("/api/place/ingest")
def place_ingest(req: PlaceIngestRequest, current_user: dict = Depends(get_current_user)):
    """무인 수집 결과 배치 기록 — 항목별 save_place_rank(하루 1점·멱등) 재사용.
    한 항목 실패가 배치를 막지 않도록 건별 무해 실패.
    (권한 게이트 없음 — 스토어 수집기 기록 경로와 동일. 추적 PC 세션 권한과 무관하게 무인 기록이 끊기지 않아야 함)"""
    try:
        from database import save_place_rank, heal_place_track_target_place_id
        saved, skipped = 0, 0
        for item in (req.results or []):
            try:
                bk = _place_registry_business_key(
                    (item.place_id or "").strip(), item.business_name or "", item.region or "")
                if not bk or not (item.keyword or "").strip():
                    skipped += 1
                    continue
                state = (item.state or "").strip() or ("노출" if item.rank else "미확인")
                save_place_rank(
                    business_key=bk,
                    keyword=item.keyword.strip(),
                    rank_position=item.rank,
                    rank_state=state,
                    business_name=item.business_name or "",
                    region=item.region or "",
                    user_id=(current_user or {}).get("id", 0),
                    # 리뷰 수는 목록 데이터에 실려 오므로 무인 수집만으로 매일 채워진다(2026-08-12).
                    # 종전엔 순위만 저장해, 리뷰는 「수동 분석에서 캡처를 붙여넣을 때만」 채워지는
                    # 구조였고 그 경로가 실제로는 한 번도 성공하지 못했다.
                    visitor_reviews=item.visitor_reviews,
                    blog_reviews=item.blog_reviews,
                )
                saved += 1
                # 첫 노출로 doc_id 를 알아냈으면 레지스트리에 채움(self-heal)
                if item.target_id and item.place_id:
                    heal_place_track_target_place_id(item.target_id, item.place_id)
            except Exception as _ie:
                skipped += 1
                logger.warning(f"플레이스 ingest 항목 건너뜀: {_ie}")
        # 📍 추적기 도착 기록(2026-09-23 · 플레이스 멈춤 감시) — 순위 표만으로는 「추적기가 왔나」를
        #    못 가른다(직원 분석도 같은 표에 쌓인다). 건수만 적는다. 실패해도 응답은 그대로.
        try:
            from place_watch import note_ingest as _pw_note
            _pw_note(len(req.results or []), saved, skipped)
        except Exception:
            pass
        return {"success": True, "data": {"saved": saved, "skipped": skipped}}
    except Exception as e:
        logger.error(f"플레이스 ingest 실패: {e}")
        return {"success": False, "error": "수집 결과 기록 중 오류가 발생했습니다."}


@app.post("/api/seo/analyze")
def seo_analyze(req: SeoAnalysisRequest, current_user: dict = Depends(get_current_user)):
    """상품 SEO 종합 진단 (인증 필수)"""
    try:
        # 플레이스 업종은 전용 어댑터로 분기(기본 shopping 은 아래 기존 경로 100% 그대로)
        if (req.vertical or "shopping") == "place":
            # 📊 분석기별 사용량(2026-09-23) — 플레이스 분석은 어디에도 세지 않았다(스토어는
            #    화면이 /cd/usage/increment 로 센다). 성공·실패 모두 1회, 실패는 따로 센다.
            #    ⚠️ 스토어 한도(daily_usage)에 더하지 않는다 — 더하면 플레이스만큼 스토어가 막힌다.
            # 🚦 하루 한도(대표 확정 2026-09-23) — 영업사원 30회 · 관리자·매니저 무제한.
            #    ⚠️ 예외를 던지면 아래 바깥 `except Exception` 이 500 으로 바꿔 버린다 → 응답을 직접 돌려준다.
            #    ⚠️ 막힌 시도는 세지 않는다(돌리지 않았으니까). 조회 실패면 막지 않는다(usage_check).
            try:
                from analyzer_usage import usage_check as _au_check, limit_message as _au_msg
                _pl_chk = _au_check((current_user or {}).get("id", 0),
                                    (current_user or {}).get("role"), "place")
                if not _pl_chk.get("can_query", True):
                    return JSONResponse(status_code=429, content={
                        "success": False, "detail": _au_msg(_pl_chk), "usage": _pl_chk})
            except Exception:
                pass
            _pl_ok = False
            try:
                _pl_res = _place_seo_analyze(req, current_user)
                _pl_ok = bool(isinstance(_pl_res, dict) and _pl_res.get("success"))
                return _pl_res
            finally:
                try:
                    from analyzer_usage import record as _au_record
                    _au_record((current_user or {}).get("id", 0), "place", ok=_pl_ok)
                except Exception:
                    pass
        # 캐시된 데이터가 있으면 재활용, 없으면 API 호출
        if req.cached_product_info:
            product_info = req.cached_product_info
            # product_name이 비어있으면 cached_competitors에서 product_id로 보완
            if not product_info.get("product_name") and req.cached_competitors:
                _fix_pid = extract_product_id_from_url(req.product_url) or ""
                if _fix_pid:
                    _matched_cp = None
                    # 1차: product_id 필드 직접 비교
                    for _cp in req.cached_competitors:
                        if str(_cp.get("product_id", "")) == _fix_pid:
                            _matched_cp = _cp
                            logger.info(f"SEO product_id 필드 매칭: {_cp.get('product_name', '')[:30]}")
                            break
                    # 2차: product_url에 PID 포함 (네이버 API link = /main/products/채널ID)
                    if not _matched_cp:
                        for _cp in req.cached_competitors:
                            if _fix_pid in (_cp.get("product_url") or ""):
                                _matched_cp = _cp
                                logger.info(f"SEO URL-PID 매칭: {_cp.get('product_name', '')[:30]}")
                                break
                    if _matched_cp:
                        product_info["product_name"] = _matched_cp.get("product_name", "")
                        product_info["price"] = _matched_cp.get("price", 0)
                        product_info["brand"] = _matched_cp.get("brand", "")
                        product_info["store_name"] = _matched_cp.get("store_name", "")
                        product_info["category1"] = _matched_cp.get("category1", "")
                        product_info["category2"] = _matched_cp.get("category2", "")
                        logger.info(f"SEO cached_product_info 보완 성공: {_matched_cp.get('product_name', '')[:30]}")
                    else:
                        logger.warning(f"SEO 매칭 실패: target_pid={_fix_pid} — product_id/URL 모두 불일치")
        elif req.cached_product_name:
            # cached_product_name이 있으면 get_product_info 불필요 → API 절약 + 429 방지
            product_info = {"product_name": req.cached_product_name}
            # cached_competitors에서 자기 상품 정보 보완 (가격/브랜드/카테고리)
            if req.cached_competitors:
                target_store = (extract_store_name_from_url(req.product_url) or "").lower()
                for _cp in req.cached_competitors:
                    cp_store = (_cp.get("store_name") or "").lower()
                    cp_url = (_cp.get("product_url") or "").lower()
                    # 스토어명 일치 또는 URL 포함으로 매칭
                    if (target_store and (cp_store == target_store or target_store in cp_url)):
                        product_info["price"] = _cp.get("price", 0)
                        product_info["brand"] = _cp.get("brand", "")
                        product_info["store_name"] = _cp.get("store_name", "")
                        product_info["category1"] = _cp.get("category1", "")
                        product_info["category2"] = _cp.get("category2", "")
                        logger.info(f"SEO product_info 캐시 보완: {_cp.get('store_name', '')}")
                        break
        elif req.cached_competitors:
            # cached_product_info/name 없지만 competitors에서 스토어명으로 매칭 시도
            # → get_product_info() API 호출 없이 상품 정보 확보 (429 방지 핵심)
            product_info = {}
            target_store = (extract_store_name_from_url(req.product_url) or "").lower()
            target_pid = extract_product_id_from_url(req.product_url) or ""
            for _cp in req.cached_competitors:
                cp_store = (_cp.get("store_name") or "").lower()
                cp_url = (_cp.get("product_url") or "").lower()
                cp_pid = str(_cp.get("product_id", ""))
                cp_matched = False
                # 매칭 1: product_id 필드 직접 비교 (API productId = 스마트스토어 상품 ID)
                if target_pid and cp_pid and target_pid == cp_pid:
                    cp_matched = True
                # 매칭 2: productId가 URL에 포함
                elif target_pid and target_pid in cp_url:
                    cp_matched = True
                # 매칭 3: 스토어명 일치 또는 URL에 스토어 슬러그 포함
                elif target_store and (cp_store == target_store or target_store in cp_url):
                    cp_matched = True
                if cp_matched:
                    product_info = {
                        "product_name": _cp.get("product_name", ""),
                        "price": _cp.get("price", 0),
                        "brand": _cp.get("brand", ""),
                        "store_name": _cp.get("store_name", ""),
                        "category1": _cp.get("category1", ""),
                        "category2": _cp.get("category2", ""),
                    }
                    logger.info(f"SEO competitors 스토어 매칭 성공: {_cp.get('product_name', '')[:30]} (store: {target_store})")
                    break
            if not product_info:
                logger.info(f"SEO competitors 스토어 매칭 실패 — get_product_info 호출 (store: {target_store})")
                try:
                    product_info = get_product_info(req.product_url, keyword=req.keyword)
                except Exception as e:
                    logger.warning(f"get_product_info 실패 (빈 값 사용): {e}")
                    product_info = {}
        else:
            try:
                product_info = get_product_info(req.product_url, keyword=req.keyword)
            except Exception as e:
                logger.warning(f"get_product_info 실패 (빈 값 사용): {e}")
                product_info = {}
        product_name = req.cached_product_name or product_info.get("product_name", "")
        product_url = req.product_url or ""

        if req.cached_rank is not None:
            rank = req.cached_rank
            page = (rank - 1) // 40 + 1 if rank > 0 else None
            competitors = req.cached_competitors or []
        else:
            try:
                _prods = _shared_crawl(req.keyword, 500)  # 공유 캐시(3h) → 과부하 방지
                rank, page, competitors = find_product_rank(
                    keyword=req.keyword, product_url=req.product_url, max_pages=5,
                    product_name=product_name, cached_products=_prods
                )
            except Exception as e:
                logger.warning(f"find_product_rank 실패 (순위 없음 처리): {e}")
                rank, page, competitors = None, None, []

        # get_product_info 실패 시 (스마트스토어 ID ≠ nvMid) → 키워드 검색에서 productId로 보완
        # 캐시된 product_name이 있으면 폴백 불필요
        if not product_name and not req.cached_product_name:
            try:
                target_pid = extract_product_id_from_url(req.product_url) or ""
                target_store = extract_store_name_from_url(req.product_url) or ""
                # 주의: 이 모듈에 동명의 라우트(search_products)가 있어 import가 가려짐 → 크롤러 함수를 별칭으로 호출
                from naver_crawler import search_products as _sp_crawler
                _prods = _sp_crawler(req.keyword, max_results=200)
                for _p in _prods:
                    p_url = _p.get("product_url", "")
                    p_pid = _p.get("product_id", "")
                    p_mall = (_p.get("store_name", "") or "").lower()
                    # 매칭 1: productId 정확 일치
                    matched = target_pid and target_pid == p_pid
                    # 매칭 2: productId가 URL에 포함 + 스토어 검증 (다른 스토어 오염 방지)
                    if not matched and target_pid and target_pid in p_url:
                        if target_store:
                            store_in_url = target_store.lower() in p_url.lower()
                            store_in_mall = p_mall == target_store.lower()
                            matched = store_in_url or store_in_mall
                        else:
                            matched = True
                    # 매칭 3: 스토어명이 URL에 포함 (스토어 슬러그 비교)
                    if not matched and target_store:
                        matched = target_store.lower() in p_url.lower()
                    if matched:
                        product_name = _p.get("product_name", "")
                        product_info["product_name"] = product_name
                        product_info["price"] = _p.get("price", 0)
                        product_info["image_url"] = _p.get("image_url", "")
                        product_info["store_name"] = _p.get("store_name", "") or target_store
                        product_info["brand"] = _p.get("brand", "")
                        product_info["category1"] = _p.get("category1", "")
                        product_info["category2"] = _p.get("category2", "")
                        logger.info(f"SEO 보완 매칭 성공: {product_name[:30]} (pid: {target_pid})")
                        break
            except Exception as e:
                logger.warning(f"SEO 폴백 검색 실패 (스킵): {e}")

        # --- 기본 데이터 수집 ---
        # 띄어쓰기 무시 비교 (상품명 "생 멸치" ↔ 키워드 "생멸치" 매칭)
        keyword_in_title = req.keyword.replace(" ", "").lower() in product_name.replace(" ", "").lower() if product_name else False
        title_length = len(product_name)
        special_chars = sum(1 for c in product_name if c in '!@#$%^&*()[]{}|<>★☆♥♡')

        my_price = product_info.get("price", 0)
        comp_prices = [c.get("price", 0) for c in competitors if c.get("price", 0) > 0]
        avg_comp_price = sum(comp_prices) / len(comp_prices) if comp_prices else 0

        # --- 10개 평가지표 계산 ---

        # 1. 상품명 최적화 (15%)
        title_score = 0
        if keyword_in_title:
            title_score += 40
        if 20 <= title_length <= 50:
            title_score += 30
        elif 10 <= title_length <= 70:
            title_score += 20
        else:
            title_score += 10
        if special_chars <= 2:
            title_score += 30
        elif special_chars <= 5:
            title_score += 15

        # 2. 가격 경쟁력 (12%)
        price_score = 0
        price_ratio = 0
        if my_price > 0 and avg_comp_price > 0:
            price_ratio = round(my_price / avg_comp_price, 2)
            if price_ratio <= 0.85:
                price_score = 100
            elif price_ratio <= 1.0:
                price_score = 80
            elif price_ratio <= 1.15:
                price_score = 60
            elif price_ratio <= 1.3:
                price_score = 40
            else:
                price_score = 20

        # 3. 검색 순위 (15%)
        rank_score = 0
        if rank:
            if rank <= 10:
                rank_score = 100
            elif rank <= 20:
                rank_score = 80
            elif rank <= 40:
                rank_score = 60
            elif rank <= 100:
                rank_score = 40
            else:
                rank_score = 20

        # 4. 리뷰 점수 (12%) — 스마트스토어 API에서 실제 값 조회, 실패 시 추정
        review_score = 0
        est_reviews = 0
        actual_review_count = None
        actual_rating = None
        review_source = "estimated"
        # 프론트가 HTML 실측 리뷰/평점을 넘기면 최우선 사용(순위 추정·불안정한 스토어 API 대신)
        if req.cached_review_count is not None:
            actual_review_count = req.cached_review_count
            review_source = "actual"
            if req.cached_rating is not None and req.cached_rating > 0:
                actual_rating = req.cached_rating
        try:
            from naver_crawler import _extract_smartstore_info
            ss_store, ss_pno = _extract_smartstore_info(product_url)
            if ss_store and ss_pno and actual_review_count is None:   # 실측 캐시 없을 때만 스토어 API 시도
                import requests as _req
                ss_api_url = f"https://smartstore.naver.com/i/v1/stores/{ss_store}/products/{ss_pno}"
                ss_headers = {
                    "User-Agent": "Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 Chrome/124.0.0.0 Mobile Safari/537.36",
                    "Accept": "application/json",
                    "Referer": f"https://smartstore.naver.com/{ss_store}/products/{ss_pno}",
                }
                ss_resp = _req.get(ss_api_url, headers=ss_headers, timeout=10)
                if ss_resp.status_code == 200:
                    ss_data = ss_resp.json()
                    review_amount = ss_data.get("reviewAmount", {})
                    if isinstance(review_amount, dict):
                        rc = review_amount.get("totalReviewCount", 0)
                        rs = review_amount.get("averageReviewScore", 0)
                        if rc is not None and rc >= 0:
                            actual_review_count = int(rc)
                        if rs is not None and rs > 0:
                            actual_rating = float(rs)
                    if actual_review_count is not None:
                        review_source = "api"
                        logger.info(f"SEO 리뷰 실제값 조회 성공: {actual_review_count}건, 평점 {actual_rating}")
        except Exception as e:
            logger.warning(f"SEO 리뷰 실제값 조회 실패 (추정값 사용): {e}")

        if actual_review_count is not None:
            est_reviews = actual_review_count
            if actual_review_count >= 500: review_score = 95
            elif actual_review_count >= 200: review_score = 80
            elif actual_review_count >= 80: review_score = 60
            elif actual_review_count >= 30: review_score = 40
            elif actual_review_count >= 10: review_score = 25
            elif actual_review_count >= 1: review_score = 15
            else: review_score = 5
        else:
            if rank:
                if rank <= 5: est_reviews = 500; review_score = 95
                elif rank <= 10: est_reviews = 200; review_score = 80
                elif rank <= 20: est_reviews = 80; review_score = 60
                elif rank <= 40: est_reviews = 30; review_score = 40
                elif rank <= 100: est_reviews = 10; review_score = 25
                else: est_reviews = 3; review_score = 10
            if not rank: review_score = 5; est_reviews = 0

        # 5. 상품 평점 (8%) — 실제값 우선, 없으면 추정
        rating_score = 0
        est_rating = 0.0
        if actual_rating is not None and actual_rating > 0:
            est_rating = actual_rating
            if actual_rating >= 4.5: rating_score = 90
            elif actual_rating >= 4.0: rating_score = 75
            elif actual_rating >= 3.5: rating_score = 60
            elif actual_rating >= 3.0: rating_score = 45
            else: rating_score = 30
        else:
            if rank:
                if rank <= 10: est_rating = 4.7; rating_score = 90
                elif rank <= 20: est_rating = 4.5; rating_score = 75
                elif rank <= 40: est_rating = 4.3; rating_score = 60
                elif rank <= 100: est_rating = 4.0; rating_score = 45
                else: est_rating = 3.8; rating_score = 30
            if not rank: est_rating = 0; rating_score = 5

        # 6. 판매실적 추정 (10%) — 순위 기반 CTR × 전환율 역산
        sales_score = 0
        est_monthly_sales = 0
        vol_available = True
        if rank:
            # 키워드 볼륨: 캐시 우선, 없으면 API 호출
            if req.cached_total_volume is not None:
                total_vol = req.cached_total_volume
            else:
                try:
                    vol_data = get_keyword_volume([req.keyword])
                    vol = vol_data[0] if vol_data else None
                    total_vol = (vol.get("monthlyPcQcCnt", 0) + vol.get("monthlyMobileQcCnt", 0)) if vol else 0
                    vol_available = vol is not None   # 조회 자체는 성공(값이 0이어도 available)
                except Exception:
                    total_vol = 0
                    vol_available = False   # 볼륨 조회 실패 → '판매 0'이 아니라 '측정 불가'

            ctr_map = {1: 0.08, 2: 0.06, 3: 0.05, 4: 0.04, 5: 0.03}
            ctr = ctr_map.get(rank, 0.015 if rank <= 10 else 0.008 if rank <= 20 else 0.003 if rank <= 40 else 0.001)
            est_monthly_sales = max(1, round(total_vol * ctr * 0.035)) if total_vol > 0 else 0

            if est_monthly_sales >= 100:
                sales_score = 95
            elif est_monthly_sales >= 50:
                sales_score = 80
            elif est_monthly_sales >= 20:
                sales_score = 60
            elif est_monthly_sales >= 5:
                sales_score = 40
            elif est_monthly_sales >= 1:
                sales_score = 20
            elif not vol_available:
                # 볼륨 조회 실패로 판매 추정 불가 → 순위 기반 보수적 폴백(리뷰/평점과 동일 원칙).
                # 일시적 API 실패가 랭크 상품의 판매점수를 0점으로 만들어 종합점수를 왜곡하는 것을 방지.
                if rank <= 5: sales_score = 60
                elif rank <= 10: sales_score = 45
                elif rank <= 20: sales_score = 35
                elif rank <= 40: sales_score = 25
                else: sales_score = 15
        if not rank:
            sales_score = 5

        # 7. 카테고리 적합도 (8%)
        category_score = 0
        product_category = product_info.get("category2", "") or product_info.get("category1", "")
        if product_category:
            # 경쟁사 카테고리 중 가장 많은 것과 비교
            comp_cats = [c.get("category2", "") or c.get("category1", "") for c in competitors if c.get("category2") or c.get("category1")]
            if comp_cats:
                from collections import Counter
                most_common_cat = Counter(comp_cats).most_common(1)[0][0] if comp_cats else ""
                if product_category == most_common_cat:
                    category_score = 100
                elif product_category in comp_cats:   # 경쟁사 카테고리 목록에 정확히 존재(부분문자열 오탐 방지)
                    category_score = 60
                else:
                    category_score = 30
            else:
                category_score = 50  # 비교 불가
        else:
            category_score = 20

        # 8. 판매처/브랜드 파워 (8%)
        brand_score = 0
        product_brand = product_info.get("brand", "")
        is_smartstore = "smartstore.naver.com" in product_url
        if product_brand:
            brand_score += 40
        if is_smartstore:
            brand_score += 30  # 스마트스토어 = 네이버 플랫폼 우대
        if product_info.get("store_name"):
            brand_score += 30
        brand_score = min(brand_score, 100)

        # 9. 네이버페이 여부 (6%)
        naverpay_score = 0
        has_naverpay = is_smartstore  # 스마트스토어는 기본 네이버페이
        if has_naverpay:
            naverpay_score = 100
        else:
            # 외부 쇼핑몰도 네이버페이 연동 가능 (확인 불가하므로 50점)
            naverpay_score = 50

        # 10. 최신성 점수 (6%) — 순위 기반 간접 추정
        freshness_score = 0
        if rank:
            if rank <= 20:
                freshness_score = 80  # 상위 노출 = 최근 활성화 가능성 높음
            elif rank <= 40:
                freshness_score = 60
            elif rank <= 100:
                freshness_score = 40
            else:
                freshness_score = 20
        if not rank:
            freshness_score = 10

        # --- 종합 점수 (가중 합산) ---
        weights = {
            'title': 0.15, 'price': 0.12, 'rank': 0.15,
            'review': 0.12, 'rating': 0.08, 'sales': 0.10,
            'category': 0.08, 'brand': 0.08, 'naverpay': 0.06,
            'freshness': 0.06
        }
        total_score = int(
            title_score * weights['title'] +
            price_score * weights['price'] +
            rank_score * weights['rank'] +
            review_score * weights['review'] +
            rating_score * weights['rating'] +
            sales_score * weights['sales'] +
            category_score * weights['category'] +
            brand_score * weights['brand'] +
            naverpay_score * weights['naverpay'] +
            freshness_score * weights['freshness']
        )

        # --- 개선 제안 ---
        suggestions = []
        if product_name and not keyword_in_title:
            suggestions.append(f"상품명에 '{req.keyword}' 키워드를 포함시키세요.")
        if title_length < 15:
            suggestions.append("상품명이 너무 짧습니다. 핵심 키워드와 속성을 추가하세요.")
        elif title_length > 60:
            suggestions.append("상품명이 너무 길면 가독성이 떨어집니다. 50자 이내를 권장합니다.")
        if special_chars > 3:
            suggestions.append("특수문자 사용을 줄이면 검색 노출에 유리합니다.")
        if price_ratio > 1.2 and avg_comp_price > 0:
            suggestions.append(f"경쟁 상품 대비 가격이 {int((price_ratio-1)*100)}% 높습니다. 가격 조정을 검토하세요.")
        if not rank:
            suggestions.append("200위 내 미노출 — 키워드 재설정 또는 상품명 최적화가 필요합니다.")
        if review_score < 50:
            suggestions.append("리뷰 수가 부족합니다. 구매 후기 이벤트나 포토리뷰 유도를 추천합니다.")
        if not has_naverpay:
            suggestions.append("네이버페이 연동 시 구매 전환율과 노출 순위가 개선됩니다.")
        if brand_score < 50:
            suggestions.append("브랜드명을 등록하고 스마트스토어 입점을 고려하세요.")
        if not suggestions:
            suggestions.append("전반적으로 양호합니다! 리뷰 확보와 찜 유도에 집중하세요.")

        # ── 데이터 신뢰 등급: 실측(스마트스토어 API) vs 추정(순위 기반)을 구분해 부착(부가 필드) ──
        import data_quality as dq
        _rev_measured = (review_source == "api")
        data_quality = {
            "review_count": dq.metric(est_reviews, dq.MEASURED if _rev_measured else dq.ESTIMATED,
                                      sources=["smartstore_api"] if _rev_measured else ["rank_based"]),
            "rating": dq.metric(est_rating, dq.MEASURED if (_rev_measured and est_rating) else dq.ESTIMATED,
                                sources=["smartstore_api"] if _rev_measured else ["rank_based"]),
            "monthly_sales": dq.metric(est_monthly_sales, dq.ESTIMATED, sources=["volume_ctr_model"]),
            "price": dq.metric((my_price or None), dq.status_from_presence(my_price or None),
                               sources=["crawl"] if my_price else []),
        }

        return {
            "success": True,
            "data": {
                "product_info": product_info,
                "keyword": req.keyword,
                "scores": {
                    "total": total_score,
                    "title": title_score,
                    "price": price_score,
                    "rank": rank_score,
                    "review": review_score,
                    "rating": rating_score,
                    "sales": sales_score,
                    "category": category_score,
                    "brand": brand_score,
                    "naverpay": naverpay_score,
                    "freshness": freshness_score,
                    "detail": {
                        "keyword_in_title": keyword_in_title,
                        "title_length": title_length,
                        "special_chars": special_chars,
                        "current_rank": rank,
                        "my_price": my_price,
                        "avg_competitor_price": int(avg_comp_price),
                        "price_ratio": price_ratio,
                        "est_reviews": est_reviews,
                        "est_rating": est_rating,
                        "review_source": review_source,
                        "est_monthly_sales": est_monthly_sales,
                        "has_naverpay": has_naverpay,
                        "is_smartstore": is_smartstore,
                        "product_brand": product_brand,
                        "product_category": product_category,
                    }
                },
                "weights": weights,
                "data_quality": data_quality,
                "suggestions": suggestions,
                "competitors": competitors[:5],
                "analyzed_at": datetime.now().isoformat(),
            }
        }
    except Exception as e:
        logger.error(f"SEO 분석 실패: {e}")
        raise HTTPException(status_code=500, detail="SEO 분석 중 오류가 발생했습니다.")


# ==================== 상품 검색 API (키워드로 쇼핑 상품 조회) ====================

class ProductSearchRequest(BaseModel):
    keyword: str
    count: int = 40

# ==================== 영업 자료 인계 보관소 (2026-09-15) ====================
# 보고서가 받아 온 자료를 제안서에 그대로 넘긴다. 같은 것을 두 번 외부에 묻지 않기 위해서다.
# ⚠️ 워커가 5개라 메모리에 담으면 보관한 워커와 꺼내는 워커가 달라진다 → DB 에 둔다(sales_bundle).

class SalesBundleRequest(BaseModel):
    payload: Dict[str, Any]


def _proposal_fetchers():
    """맞춤제안서 재료에 서버가 더 받아 붙이는 자료(2026-12-14 영업팀 요청 — 월별·요일 검색 추이가 틀리거나 비었다).

    · search_months / search_days — 네이버 통합검색 월별 13개월 · 일별 28일(키워드만으로 조회 · 24시간 재사용)
    · datalab — 상품 분류를 못 읽어 「생활/건강」 기본 분류로 잰 쇼핑인사이트를 상세페이지의 분류로 다시 받는다
      (category_known — 그 분류를 코드로 바꿀 수 없으면 다시 받지 않는다 · skip — 통합검색에서 받은 추이는 또 받지 않는다)
    어느 것이 실패해도 제안서는 나온다(그 칸이 「미확인」이 될 뿐).

    안전 밸브 — 데이터랩 하루 한도가 빠듯해지면 서버 .env 에 PROPOSAL_EXTRA_FETCH_ENABLED=false 를 넣고 **컨테이너를 다시 띄워** 끈다
    (값은 프로세스가 뜰 때 읽는다 — .env 만 고쳐서는 바뀌지 않는다 · compose env_file).
    끄면 화면이 받아 둔 자료만으로 제안서를 만든다(종전 동작)."""
    if os.getenv("PROPOSAL_EXTRA_FETCH_ENABLED", "true").strip().lower() in ("false", "0", "off", "no"):
        return {}
    import datalab as _dl
    return {
        "search_months": _dl.get_proposal_search_months,
        "search_days": _dl.get_proposal_search_days,
        "datalab": lambda kw, c1, c2, c3, rel, skip=(): _dl.analyze_datalab(kw, c1, rel, c2, c3, skip=skip),
        "category_known": _dl.category_known,
    }


@app.post("/api/sales-bundle")
def sales_bundle_put(req: SalesBundleRequest, current_user: dict = Depends(get_current_user)):
    """영업 자료 인계 — 받아 둔 자료를 보관하고 키를 돌려준다 (인증 필수)."""
    from database import _get_conn
    import sales_bundle
    payload = req.payload
    if isinstance(payload, dict) and payload.get("v3"):
        # 맞춤제안서 v3 — 제안서 재료·문장을 붙여 보관한다(실패해도 원본은 그대로 보관).
        try:
            import proposal_v3
            payload = proposal_v3.enrich(payload, fetch=_proposal_fetchers())
        except Exception as e:
            logger.warning(f"[sales-bundle] 제안서 v3 정리 생략: {e}")
    conn = _get_conn()
    try:
        key = sales_bundle.put(conn, payload, user_id=current_user.get("id"))
        conn.commit()
        return {"success": True, "key": key, "ttl_seconds": sales_bundle.TTL_SECONDS}
    except ValueError as e:
        # 너무 크면 보관하지 않는다 — 잘라 넣으면 제안서가 반쪽 자료로 그럴듯한 장표를 그린다.
        logger.warning(f"[sales-bundle] 보관 생략: {e}")
        raise HTTPException(status_code=413, detail=str(e))
    except Exception as e:
        logger.error(f"[sales-bundle] 보관 실패: {e}")
        raise HTTPException(status_code=500, detail="인계 자료 보관 중 오류가 발생했습니다.")
    finally:
        conn.close()


@app.get("/api/sales-bundle/{key}")
def sales_bundle_take(key: str, current_user: dict = Depends(get_current_user)):
    """영업 자료 인계 — 한 번만 꺼낸다. 없거나 수명이 지났으면 found=False (인증 필수).

    ⚠️ 못 찾아도 **오류가 아니다.** 부르는 쪽(제안서)은 이때 평소 경로로 돌아가면 된다.
       404 로 만들면 제안서가 오류 화면을 띄워 「자료가 없다」가 「고장」으로 보인다.
    """
    from database import _get_conn
    import sales_bundle
    conn = _get_conn()
    try:
        data = sales_bundle.take(conn, key)
        conn.commit()
        if data is None:
            return {"success": True, "found": False}
        return {"success": True, "found": True, "data": data}
    except Exception as e:
        logger.error(f"[sales-bundle] 조회 실패: {e}")
        return {"success": True, "found": False}
    finally:
        conn.close()


@app.post("/api/products/search")
def search_products(req: ProductSearchRequest, current_user: dict = Depends(get_current_user)):
    """네이버 쇼핑에서 키워드로 상품 검색 (인증 필수)"""
    try:
        from naver_crawler import search_naver_shopping_api, _parse_api_item
        result = search_naver_shopping_api(req.keyword, display=min(req.count, 100), retry_on_429=True)
        items = result.get("items", [])
        products = [_parse_api_item(item, idx + 1) for idx, item in enumerate(items)]
        return {
            "success": True,
            "data": {
                "keyword": req.keyword,
                "total": result.get("total", 0),
                "products": products,
                "searched_at": datetime.now().isoformat(),
            }
        }
    except Exception as e:
        logger.error(f"상품 검색 실패: {e}")
        raise HTTPException(status_code=500, detail="상품 검색 중 오류가 발생했습니다.")


# ==================== 연관/황금 키워드 API ====================

class RelatedKeywordRequest(BaseModel):
    keyword: str

@app.post("/api/keywords/related")
def related_keywords(req: RelatedKeywordRequest, current_user: dict = Depends(get_current_user)):
    """연관 키워드 + 황금 키워드 분석 (인증 필수)"""
    try:
        # 네이버 검색광고 API에서 연관 키워드 가져오기
        from naver_crawler import (
            get_keyword_volume as _get_kw_vol,
            SEARCHAD_API_KEY, SEARCHAD_SECRET_KEY, SEARCHAD_CUSTOMER_ID,
            _generate_searchad_signature, _safe_int, _safe_float
        )
        import requests as req_lib

        all_keywords = []
        # 검색광고 조회가 실제로 성공했는가(2026-11-16 가산) — 실패해도 success:true + 빈 목록이라
        # 화면이 「0개 ✅ 실측」으로 그리던 것을 가른다. 키가 없으면 조회를 안 했으니 False.
        lookup_ok = False

        # 검색광고 API 연관 키워드 조회 (retry 포함)
        if SEARCHAD_API_KEY and SEARCHAD_SECRET_KEY and SEARCHAD_CUSTOMER_ID:
            uri = "/keywordstool"
            method = "GET"
            url = f"https://api.searchad.naver.com{uri}"
            # ⚠️ keywordstool 은 hintKeywords 에 공백이 있으면 400 을 낸다(naver_crawler 와 같은 규칙 ·
            # 2026-08-05 실측). 여기만 원문을 보내 띄어 쓴 키워드는 연관 키워드가 늘 비었다(2026-11-16 확인).
            params = {"hintKeywords": (req.keyword or "").strip().replace(" ", ""), "showDetail": "1"}
            data = {}
            max_retries = 2
            for attempt in range(max_retries + 1):
                try:
                    timestamp = str(int(time.time() * 1000))
                    signature = _generate_searchad_signature(timestamp, method, uri)
                    headers = {
                        "X-Timestamp": timestamp,
                        "X-API-KEY": SEARCHAD_API_KEY,
                        "X-Customer": SEARCHAD_CUSTOMER_ID,
                        "X-Signature": signature,
                    }
                    resp = req_lib.get(url, params=params, headers=headers, timeout=10)
                    resp.raise_for_status()
                    data = resp.json()
                    lookup_ok = True
                    break
                except Exception as retry_err:
                    if attempt < max_retries:
                        import logging as _log
                        _log.getLogger(__name__).warning(f"검색광고 API 재시도 ({attempt+1}/{max_retries}): {retry_err}")
                        time.sleep(0.5)
                    else:
                        import logging as _log
                        _log.getLogger(__name__).warning(f"검색광고 API 요청 실패 (재시도 소진): {retry_err}")

            # 스토어명/사업자명 필터용 패턴
            import re as _re
            # 스토어명/브랜드명 패턴: 영문+숫자 조합(shop123), 한글 고유명사 느낌(OO상사, OO몰)
            store_suffixes = ['스토어', '몰', '마켓', '샵', 'store', 'shop', 'mall', 'market',
                              '공식', '본사', '직영', '판매', '무역', '상사', '유통', '컴퍼니',
                              '코리아', '글로벌', '엔터', '그룹', '홈', '닷컴', '.com', '.co.kr']

            def _is_likely_store_name(kw, seed):
                """스토어명/사업자명일 가능성이 높은 키워드 필터링"""
                kw_lower = kw.lower().strip()
                seed_lower = seed.lower().strip()
                # 1. 시드 키워드의 핵심 단어가 포함되지 않으면 노이즈
                seed_words = [w for w in seed_lower.split() if len(w) >= 2]
                has_seed_match = any(w in kw_lower for w in seed_words) if seed_words else (seed_lower in kw_lower)
                # 2. 스토어/사업자 접미사 체크
                has_store_suffix = any(s in kw_lower for s in store_suffixes)
                # 3. 영문만으로 구성된 짧은 키워드 (브랜드명 가능성)
                is_short_english = len(kw) <= 12 and _re.match(r'^[a-zA-Z0-9]+$', kw)
                # 스토어명 판정: 시드 키워드와 무관 + 스토어 접미사 포함, 또는 시드와 무관한 영문 단독
                if has_store_suffix and not has_seed_match:
                    return True
                if is_short_english and not has_seed_match:
                    return True
                return False

            for kd in data.get("keywordList", []):
                rel_kw = kd.get("relKeyword", "")
                pc = _safe_int(kd.get("monthlyPcQcCnt"))
                mobile = _safe_int(kd.get("monthlyMobileQcCnt"))
                total_volume = pc + mobile
                comp_idx = kd.get("compIdx", "")

                # 스토어명/사업자명 필터
                is_store = _is_likely_store_name(rel_kw, req.keyword)

                # 황금키워드 판별: 검색량 적당 + 경쟁 낮음 + 스토어명 아님 + 시드 키워드 관련성
                seed_words = [w for w in req.keyword.lower().split() if len(w) >= 2]
                has_relevance = any(w in rel_kw.lower() for w in seed_words) if seed_words else (req.keyword.lower() in rel_kw.lower())

                is_golden = (
                    100 <= total_volume <= 5000 and
                    comp_idx in ("낮음", "LOW", "") and
                    not is_store and
                    has_relevance
                )

                all_keywords.append({
                    "keyword": rel_kw,
                    "monthlyPcQcCnt": pc,
                    "monthlyMobileQcCnt": mobile,
                    "totalVolume": total_volume,
                    "compIdx": comp_idx,
                    "isGolden": is_golden,
                    "isStoreName": is_store,
                    "monthlyAvePcClkCnt": _safe_float(kd.get("monthlyAvePcClkCnt")),
                    "monthlyAveMobileClkCnt": _safe_float(kd.get("monthlyAveMobileClkCnt")),
                })

        # 정렬: 황금키워드 우선, 그 다음 검색량순
        golden = sorted([k for k in all_keywords if k["isGolden"]], key=lambda x: -x["totalVolume"])
        others = sorted([k for k in all_keywords if not k["isGolden"]], key=lambda x: -x["totalVolume"])

        return {
            "success": True,
            "data": {
                "seed_keyword": req.keyword,
                "golden_keywords": golden[:20],
                "related_keywords": others[:30],
                # 검색량 상위 300개(2026-11-16 가산) — 위 50개만으로는 상품에 맞는 중소 키워드가 잘린다
                # (11/13 사고: 상위가 빼빼로 계열로 채워짐). 키워드 적합도 판정(keyword_fit)이 이 묶음까지 본다. 4칸만.
                "pool": [{"keyword": k["keyword"], "monthlyPcQcCnt": k["monthlyPcQcCnt"],
                          "monthlyMobileQcCnt": k["monthlyMobileQcCnt"], "totalVolume": k["totalVolume"],
                          "compIdx": k["compIdx"]}
                         for k in sorted((k for k in all_keywords if not k["isStoreName"]),
                                         key=lambda x: -x["totalVolume"])[:300]],
                "total_found": len(all_keywords),
                "lookup_ok": lookup_ok,
                "analyzed_at": datetime.now().isoformat(),
            }
        }
    except Exception as e:
        logger.error(f"연관 키워드 분석 실패: {e}")
        raise HTTPException(status_code=500, detail="연관 키워드 분석 중 오류가 발생했습니다.")


# ==================== 키워드 적합도 판정 API (2026-11-16) ====================
# 로직분석 보고서 화면이 이미 받아 둔 자료(연관어·상품명·카테고리·태그·1페이지 타사)로
# 「이 상품을 찾는 말인가」를 판정한다. 네이버 호출 없음. 규칙은 제안서와 같은 곳(proposal_facts.make_gate → keyword_fit).

class KeywordFitRequest(BaseModel):
    payload: Dict[str, Any]


@app.post("/api/keywords/fit")
def keywords_fit(req: KeywordFitRequest, current_user: dict = Depends(get_current_user)):
    """키워드 적합도 — 통과/탈락(사유 코드)을 돌려준다 (인증 필수). 실패해도 화면은 종전처럼 그린다."""
    try:
        import proposal_facts as _pf
        import keyword_fit as _kf
        b = req.payload if isinstance(req.payload, dict) else {}
        gate = _pf.make_gate(b)
        rows, excluded = _pf.gate_rows(_pf._keyword_rows(b.get("related")), gate)
        targets = _pf.pick_targets(rows, b.get("keyword") or "")
        return {"success": True, "data": {
            "passed": [r["keyword"] for r in rows],
            "targets": [{"keyword": r["keyword"], "total": r["total"], "comp": r["comp"]} for r in targets],
            # 「상품명에 넣을 후보」 — 공략 키워드 중 시즌어·정보 탐색어를 뺀 것(시즌어는 며칠 뒤 지나간다)
            "nameCandidates": [{"keyword": r["keyword"], "total": r["total"]} for r in targets
                               if _kf.name_worthy(r["keyword"], b.get("keyword") or "")],
            "golden": [r["keyword"] for r in rows if r.get("golden")],
            # 화면 표시는 검색량 상위 80개까지 — 전체 개수는 excludedTotal(화면이 「N개 중 80개」로 적는다)
            "excluded": excluded[:80],
            "excludedTotal": len(excluded),
            "reasons": _kf.REASONS,
            "gate": gate.describe(),
        }}
    except Exception as e:
        logger.warning(f"[keywords/fit] 판정 실패: {e}")
        raise HTTPException(status_code=500, detail="키워드 적합도 판정 중 오류가 발생했습니다.")


# ==================== 상품명 키워드 분석 API ====================

class ProductNameAnalysisRequest(BaseModel):
    product_names: List[str]  # 분석할 상품명 목록
    keyword: str = ""  # 기준 키워드 (선택)

@app.post("/api/product-name/analyze")
def analyze_product_names(req: ProductNameAnalysisRequest, current_user: dict = Depends(get_current_user)):
    """상품명에서 키워드 추출 및 빈도 분석 (인증 필수)"""
    try:
        import re as re_mod
        from collections import Counter

        all_words = []
        name_analyses = []

        for name in req.product_names[:50]:  # 최대 50개
            # 특수문자 제거 후 단어 분리
            cleaned = re_mod.sub(r'[^\w\s가-힣a-zA-Z0-9]', ' ', name)
            words = [w.strip() for w in cleaned.split() if len(w.strip()) >= 2]
            all_words.extend(words)

            # 개별 상품명 분석
            analysis = {
                "original": name,
                "word_count": len(words),
                "char_count": len(name),
                "words": words,
                "has_keyword": req.keyword.lower() in name.lower() if req.keyword else None,
                "special_char_count": sum(1 for c in name if c in '!@#$%^&*()[]{}|<>★☆♥♡~'),
            }
            name_analyses.append(analysis)

        # 빈도 분석
        word_freq = Counter(all_words)
        top_keywords = [
            {"word": word, "count": count, "ratio": round(count / max(1, min(len(req.product_names), 50)) * 100, 1)}
            for word, count in word_freq.most_common(30)
        ]

        # 2글자 조합 (바이그램) 분석
        bigrams = []
        for name in req.product_names[:50]:
            cleaned = re_mod.sub(r'[^\w\s가-힣a-zA-Z0-9]', ' ', name)
            words = [w.strip() for w in cleaned.split() if len(w.strip()) >= 2]
            for i in range(len(words) - 1):
                bigrams.append(f"{words[i]} {words[i+1]}")

        bigram_freq = Counter(bigrams)
        top_bigrams = [
            {"phrase": phrase, "count": count}
            for phrase, count in bigram_freq.most_common(15)
        ]

        # 평균 상품명 길이
        avg_length = sum(len(n) for n in req.product_names) / len(req.product_names) if req.product_names else 0

        return {
            "success": True,
            "data": {
                "total_analyzed": len(req.product_names),
                "avg_name_length": round(avg_length, 1),
                "top_keywords": top_keywords,
                "top_bigrams": top_bigrams,
                "name_analyses": name_analyses[:20],
                "keyword_coverage": (
                    round(sum(1 for a in name_analyses if a["has_keyword"]) / len(name_analyses) * 100, 1)
                    if req.keyword and name_analyses else None
                ),
                "analyzed_at": datetime.now().isoformat(),
            }
        }
    except Exception as e:
        logger.error(f"상품명 분석 실패: {e}")
        raise HTTPException(status_code=500, detail="상품명 분석 중 오류가 발생했습니다.")


# ==================== 광고주 맞춤 분석 리포트 API ====================

class AdvertiserAnalysisRequest(BaseModel):
    keyword: str
    product_url: str

    @field_validator('keyword')
    @classmethod
    def validate_keyword(cls, v):
        if not v or not v.strip() or len(v) > 100:
            raise ValueError('유효한 키워드를 입력하세요 (1~100자)')
        return v.strip()

    @field_validator('product_url')
    @classmethod
    def validate_url(cls, v):
        if not v or not v.startswith(('http://', 'https://')):
            raise ValueError('유효한 상품 URL을 입력하세요')
        return v

def compute_advertiser_report(keyword: str, product_url: str, enqueue_on_miss: bool = True):
    """광고주 맞춤 분석 — 엔드포인트/스케줄러 공용 재사용 함수. {"success","data"} 반환.

    ⚠️ enqueue_on_miss — 기본 True(직원이 화면에서 부른 것은 진짜 요청이니 종전대로 큐에 넣는다).
       **08:30 분석 배치가 키워드마다 이 함수를 빌려 쓴다**(auto_analysis). 그 경로는 False 로
       불러야 배치가 자기 일을 큐에 되돌려 넣지 않는다 — 2026-09-12 실측에서 이 경로 하나로
       하루 수백 건이 들어오고 있었다(PR #199 는 auto_analysis·scheduler 의 **직접** 호출만
       막았고, 배치가 화면용 함수를 빌려 쓰는 이 경로를 세지 않았다).
    """
    from types import SimpleNamespace
    req = SimpleNamespace(keyword=keyword, product_url=product_url)
    try:
        from naver_crawler import search_naver_shopping_api, _parse_api_item

        # 1) 광고주 상품 정보 조회
        #    keyword를 함께 넘겨 빠른 키워드-검색 경로를 사용 → 가격/카테고리까지 채움
        #    (미전달 시 my_price 0원·주요카테고리 공란 발생)
        product_info = get_product_info(req.product_url, keyword=req.keyword,
                                        enqueue_on_miss=enqueue_on_miss)

        # get_product_info 실패 시 (스마트스토어 ID ≠ nvMid) → 키워드 검색에서 productId로 보완
        if not product_info.get("product_name"):
            from naver_crawler import extract_product_id_from_url as _extract_pid
            from naver_crawler import extract_store_name_from_url as _extract_store
            from naver_crawler import search_products as _sp
            target_pid = _extract_pid(req.product_url) or ""
            target_store = _extract_store(req.product_url) or ""
            _prods = _sp(req.keyword, max_results=200, enqueue_on_miss=enqueue_on_miss)
            for _p in _prods:
                p_url = _p.get("product_url", "")
                p_pid = _p.get("product_id", "")
                matched = target_pid and (target_pid in p_url or target_pid == p_pid)
                if not matched and target_store:
                    matched = target_store.lower() in p_url.lower()
                if matched:
                    product_info["product_name"] = _p.get("product_name", "")
                    product_info["price"] = _p.get("price", 0)
                    product_info["image_url"] = _p.get("image_url", "")
                    product_info["store_name"] = _p.get("store_name", "") or target_store
                    product_info["brand"] = _p.get("brand", "")
                    product_info["category"] = _p.get("category2") or _p.get("category1") or ""
                    logger.info(f"광고주분석 보완 매칭 성공: {product_info['product_name'][:30]} (pid: {target_pid})")
                    break

        # 2~3) 키워드로 1회만 검색 → 순위 계산 + 1페이지(상위 80) 분석에 공용 사용
        #      (기존엔 find_product_rank 내부 검색 + 쇼핑 API 재검색으로 같은 키워드를 두 번 호출)
        #      매칭 로직은 그대로(cached_products로 결과만 재사용). retry_on_429=True로 429 빈결과 방지.
        # [A] 수집 깊이 1000→500 + [B] 3시간 공유 캐시. 같은 키워드를 여러 직원/워커가 분석하면
        #     _shared_crawl가 1회 크롤 결과를 공유(캐시 우선, 실패 시 직접 크롤 폴백 → 분석 안 멈춤).
        all_products = _shared_crawl(req.keyword, 500, enqueue_on_miss=enqueue_on_miss)
        rank, page, top_competitors = find_product_rank(
            keyword=req.keyword, product_url=req.product_url, max_pages=5,
            product_name=product_info.get("product_name", ""),
            cached_products=all_products,
            enqueue_on_miss=enqueue_on_miss,
        )
        page1_products = all_products[:80]
        if not page1_products:
            logger.warning(f"광고주분석: 쇼핑 API 결과 0건 (keyword={req.keyword}) → 평균가 산출 불가")
        # 쇼핑 시장 자료(1페이지 경쟁 상품)가 있는가 — 없으면 0원·0%·「노출 안 됨」·시작값 점수를
        # 진짜 값처럼 내지 않는다(2026-11-16 · 보고서 빈칸 문구 고침 · 대표 「보고서 문구 — ①ⓐ ②ⓐ ③ⓐ」).
        # ⚠️ 자료가 있으면 아래 문장·점수는 종전과 한 글자도 같다.
        market_ok = bool(page1_products)

        # 4) 경쟁사 비교 분석 데이터 구성
        my_price = product_info.get("price", 0)
        my_name = product_info.get("product_name", "")

        # [R1] 자기상품 정보 보완: 순위는 잡혔는데(=순위검색에서 내 상품을 찾음) my_price/my_name이 비면
        #      같은 순위검색 결과(all_products)에서 내 상품을 재매칭해 채운다.
        #      (없으면 "상품 가격/상품명을 확인할 수 없습니다"가 뜨는데, 이미 순위로 존재하므로 모순)
        if (not my_name or not my_price) and rank and all_products:
            try:
                from naver_crawler import extract_product_id_from_url as _epid, extract_store_name_from_url as _estore
                _tpid = _epid(req.product_url) or ""
                _tstore = (_estore(req.product_url) or "").lower()
                for _p in all_products:
                    _u = (_p.get("product_url") or "")
                    _hit = (_tpid and (_tpid in _u or _tpid == _p.get("product_id", ""))) or (_tstore and _tstore in _u.lower())
                    if _hit:
                        if not my_name:
                            my_name = _p.get("product_name", "") or my_name
                            product_info["product_name"] = my_name
                        if not my_price:
                            my_price = _p.get("price", 0) or my_price
                            product_info["price"] = my_price
                        if not product_info.get("store_name"):
                            product_info["store_name"] = _p.get("store_name", "")
                        if not product_info.get("brand"):
                            product_info["brand"] = _p.get("brand", "")
                        if not product_info.get("category"):
                            product_info["category"] = _p.get("category2") or _p.get("category1") or ""
                        logger.info(f"[R1] 자기상품 정보 순위검색 결과로 보완: {(my_name or '')[:30]} / {my_price}원 (rank {rank})")
                        break
            except Exception as _e:
                logger.warning(f"[R1] 자기상품 보완 실패(무시): {_e}")

        competitor_comparison = []
        prices = []
        review_counts = []
        name_lengths = []

        for p in page1_products[:80]:
            has_keyword = req.keyword.lower() in p.get("product_name", "").lower()
            comp_item = {
                "rank": p["rank"],
                "product_name": p["product_name"],
                "store_name": p["store_name"],
                "price": p["price"],
                "brand": p.get("brand", ""),
                "category": ' > '.join([x for x in [p.get("category1",""), p.get("category2",""), p.get("category3","")] if x]) or "-",
                "image_url": p.get("image_url", ""),
                "product_type": p.get("product_type", ""),
                "has_keyword_in_name": has_keyword,
                "name_length": len(p["product_name"]),
            }
            competitor_comparison.append(comp_item)
            if p["price"] > 0:
                prices.append(p["price"])
            name_lengths.append(len(p["product_name"]))

        # 통계 계산
        avg_price = int(sum(prices) / len(prices)) if prices else 0
        min_price = min(prices) if prices else 0
        max_price = max(prices) if prices else 0
        avg_name_length = round(sum(name_lengths) / len(name_lengths), 1) if name_lengths else 0
        keyword_in_name_ratio = round(
            sum(1 for c in competitor_comparison if c["has_keyword_in_name"]) / len(competitor_comparison) * 100, 1
        ) if competitor_comparison else 0

        # 5) 마케터 관점 심층 전략 분석
        strategies = []
        # 띄어쓰기 무시 비교 (상품명 "생 멸치" ↔ 키워드 "생멸치" 매칭)
        my_has_keyword = req.keyword.replace(" ", "").lower() in my_name.replace(" ", "").lower() if my_name else False
        my_name_len = len(my_name)

        # ── 경쟁사 패턴 심층 분석 ──
        top5 = page1_products[:5] if page1_products else []
        top10 = page1_products[:10] if page1_products else []

        # 가격대 분포 분석
        price_bands = {"저가": 0, "중가": 0, "고가": 0}
        if avg_price > 0:
            for p in prices:
                if p < avg_price * 0.7:
                    price_bands["저가"] += 1
                elif p > avg_price * 1.3:
                    price_bands["고가"] += 1
                else:
                    price_bands["중가"] += 1
        dominant_band = max(price_bands, key=price_bands.get) if any(price_bands.values()) else "중가"

        # 브랜드 집중도 분석
        brand_map = {}
        store_map = {}
        for p in page1_products[:80]:
            b = p.get("brand") or ""
            s = p.get("store_name") or ""
            if b:
                brand_map[b] = brand_map.get(b, 0) + 1
            if s:
                store_map[s] = store_map.get(s, 0) + 1
        top_brands = sorted(brand_map.items(), key=lambda x: -x[1])[:3]
        top_stores = sorted(store_map.items(), key=lambda x: -x[1])[:3]
        total_analyzed = min(len(page1_products), 80)
        brand_concentration = (top_brands[0][1] / max(total_analyzed, 1) * 100) if top_brands else 0

        # 카테고리 분석 (대>중>소 계층 경로)
        cat_map = {}
        for p in page1_products[:80]:
            parts = [x for x in [p.get("category1",""), p.get("category2",""), p.get("category3","")] if x]
            cat = ' > '.join(parts) if parts else "기타"
            cat_map[cat] = cat_map.get(cat, 0) + 1
        top_cat = max(cat_map, key=cat_map.get) if cat_map else "-"
        cat_share = round(cat_map.get(top_cat, 0) / max(total_analyzed, 1) * 100)

        # 상품명 키워드 위치 패턴 분석
        kw_front_count = 0  # 키워드가 상품명 앞부분(30%)에 위치
        kw_total = 0
        for p in page1_products[:80]:
            pname = p.get("product_name", "")
            kw_pos = pname.lower().find(req.keyword.lower())
            if kw_pos >= 0:
                kw_total += 1
                if kw_pos < len(pname) * 0.3:
                    kw_front_count += 1

        # 상위 5개 공통 키워드 패턴 추출
        from collections import Counter
        all_words = []
        for p in top5:
            words = p.get("product_name", "").replace("[", " ").replace("]", " ").replace("/", " ").split()
            all_words.extend([w for w in words if len(w) >= 2 and w.lower() != req.keyword.lower()])
        common_words = [w for w, c in Counter(all_words).most_common(8) if c >= 2]

        # TOP10 평균가
        top5_prices = [p["price"] for p in top5 if p.get("price", 0) > 0]
        top5_avg = int(sum(top5_prices) / len(top5_prices)) if top5_prices else avg_price

        # ── 전략 1: 가격 포지셔닝 & 소구점 전략 ──
        price_insights = []
        price_actions = []
        if my_price > 0 and avg_price > 0:
            price_ratio = my_price / avg_price
            top5_ratio = my_price / top5_avg if top5_avg > 0 else 1
            if price_ratio > 1.2:
                price_insights.append(f"현재 가격({my_price:,}원)이 경쟁 평균({avg_price:,}원) 대비 {round((price_ratio-1)*100)}% 높습니다. 이 가격대에서는 '프리미엄 소구'가 필수입니다.")
                price_insights.append(f"1페이지 가격 분포: 저가 {price_bands['저가']}개 | 중가 {price_bands['중가']}개 | 고가 {price_bands['고가']}개 — {dominant_band} 상품이 지배적입니다.")
                price_actions.append("프리미엄 전략: 상세페이지에 '원재료 차별화', '제조 공정', '인증' 등 가격 정당성을 시각적으로 어필하세요.")
                price_actions.append(f"가격 심리 전략: {avg_price:,}원대 쿠폰(첫구매 할인, 리뷰 적립)으로 실구매가를 경쟁가 수준으로 맞추세요.")
                price_actions.append("묶음/세트 구성으로 개당 단가를 낮추면 가격 비교에서 유리해집니다.")
            elif price_ratio < 0.8:
                price_insights.append(f"현재 가격({my_price:,}원)이 경쟁 평균({avg_price:,}원) 대비 {round((1-price_ratio)*100)}% 저렴합니다. 가성비를 핵심 소구점으로 활용하세요.")
                price_insights.append(f"TOP10 평균({top5_avg:,}원)과 비교하면 진입 장벽이 낮아 초기 판매량 확보에 유리합니다.")
                price_actions.append("상품명/썸네일에 '가성비', '최저가', '특가' 등 가격 메리트를 직접 표기하세요.")
                price_actions.append("저가 포지션의 약점(품질 의심)을 상세페이지 리뷰 섹션과 인증서로 보완하세요.")
                price_actions.append(f"마진 여유가 있다면 '무료배송' 또는 '사은품 증정'으로 전환율을 높이세요.")
            else:
                price_insights.append(f"현재 가격({my_price:,}원)이 경쟁 평균({avg_price:,}원)과 유사한 적정가 구간입니다.")
                price_insights.append(f"가격 차별화가 어려운 구간이므로 '비가격 경쟁력'이 핵심입니다.")
                price_actions.append("같은 가격이면 '무료배송', '당일출고', '사은품'이 클릭률을 좌우합니다.")
                price_actions.append("네이버페이 적립, 카드 즉시할인 등 체감 할인 요소를 적극 활용하세요.")
                price_actions.append("후기 수가 적다면 '리뷰 이벤트'로 초기 신뢰도를 확보하는 게 가격보다 중요합니다.")
        elif not market_ok:
            # 경쟁 상품 가격이 없다 — 0원 문장을 만들지 않는다
            if my_price > 0:
                price_insights.append(f"현재 판매가는 {my_price:,}원입니다. 경쟁 상품 가격 자료가 없어 가격 비교는 넣지 않았습니다.")
            else:
                price_insights.append("경쟁 상품 가격 자료가 없어 가격 비교는 넣지 않았습니다.")
        else:
            price_insights.append(f"상품 가격 정보를 확인할 수 없습니다. 1페이지 평균가는 {avg_price:,}원입니다.")
            price_actions.append(f"경쟁 상품 가격대({min_price:,}~{max_price:,}원)를 참고해 포지셔닝을 결정하세요.")
            price_actions.append(f"TOP10 평균가({top5_avg:,}원) 이하로 진입하면 초기 클릭률 확보에 유리합니다.")

        # 가격 전략별 추천 광고 품목
        price_recs = []
        if my_price > 0 and avg_price > 0 and my_price / avg_price > 1.2:
            price_recs = [
                {"name": "체험단 마케팅", "reason": "프리미엄 가격의 정당성을 실사용 후기로 증명하여 구매 전환율을 높일 수 있습니다."},
                {"name": "고객 참여형 이벤트", "reason": "알림받기·리뷰 이벤트로 가격 부담을 상쇄하는 혜택을 제공하세요."},
                {"name": "올해의 시상·수상·선정 상패", "reason": "수상 이력은 프리미엄 가격의 가장 강력한 근거입니다. 썸네일과 상세페이지에 배치하세요."},
            ]
        elif my_price > 0 and avg_price > 0 and my_price / avg_price < 0.8:
            price_recs = [
                {"name": "쇼핑검색광고", "reason": "가격 경쟁력이 있으므로 광고 노출만 확보하면 클릭률과 전환율이 높을 수 있습니다."},
                {"name": "CPA 리워드 마케팅", "reason": "저렴한 가격 + 리워드 혜택으로 초기 구매 건수를 빠르게 쌓을 수 있습니다."},
                {"name": "성과형 디스플레이 광고", "reason": "가성비 소구로 넓은 타겟에게 노출 시 전환 효율이 높습니다."},
            ]
        else:
            price_recs = [
                {"name": "고객 참여형 이벤트", "reason": "비슷한 가격대에서는 리뷰 이벤트·알림받기로 체감 혜택을 만들어 차별화하세요."},
                {"name": "마케팅 메세지", "reason": "기존 고객에게 재구매 유도 메세지를 발송하여 반복 매출을 확보하세요."},
            ]

        strategies.append({
            "area": "가격 포지셔닝 & 소구점",
            "icon": "💰",
            "severity": "high" if my_price > 0 and avg_price > 0 and my_price / avg_price > 1.2 else "low" if my_price > 0 and avg_price > 0 and my_price / avg_price < 0.8 else "medium",
            "insights": price_insights,
            "actions": price_actions,
            "recommendations": price_recs,
        })

        # ── 전략 2: 상품명 SEO 최적화 전략 ──
        seo_insights = []
        seo_actions = []
        if my_name:
            if my_has_keyword:
                _stripped = my_name.replace(" ", "")
                kw_pos = _stripped.lower().find(req.keyword.replace(" ", "").lower())
                if kw_pos < 0:
                    # 가드: my_has_keyword=True인데 매칭 실패한 예외 케이스
                    seo_insights.append(f"핵심 키워드 '{req.keyword}'가 상품명에 포함되어 있습니다.")
                else:
                    pos_pct = round(kw_pos / max(len(_stripped), 1) * 100)
                    _loc = "맨 앞" if pos_pct == 0 else f"{pos_pct}% 지점"
                    seo_insights.append(f"핵심 키워드 '{req.keyword}'가 상품명의 {_loc}에 위치합니다." + (" 앞부분 배치로 SEO에 유리합니다." if pos_pct < 30 else " 가능하면 앞부분(30% 이내)에 배치하면 노출 확률이 높아집니다."))
            elif not market_ok:
                seo_insights.append(f"상품명에 '{req.keyword}' 키워드가 없습니다. 검색 노출을 위해 상품명에 넣는 것을 권합니다.")
                seo_actions.append(f"상품명 앞부분에 '{req.keyword}'를 반드시 추가하세요. 키워드 앞부분 배치가 검색 노출에 가장 큰 영향을 줍니다.")
            else:
                seo_insights.append(f"상품명에 '{req.keyword}' 키워드가 없습니다. 1페이지 상품 중 {keyword_in_name_ratio}%가 포함하고 있어 필수 삽입이 필요합니다.")
                seo_actions.append(f"상품명 앞부분에 '{req.keyword}'를 반드시 추가하세요. 키워드 앞부분 배치가 검색 노출에 가장 큰 영향을 줍니다.")

            if market_ok:
                seo_insights.append(f"현재 상품명 길이: {my_name_len}자 (1페이지 평균: {avg_name_length:.0f}자)")
            else:
                seo_insights.append(f"현재 상품명 길이: {my_name_len}자")
            if kw_total > 0:
                seo_insights.append(f"1페이지 상품 중 {round(kw_front_count/max(kw_total,1)*100)}%가 키워드를 상품명 앞쪽에 배치하고 있습니다.")

            if common_words:
                seo_actions.append(f"TOP10 상품에서 반복 등장하는 키워드: [{', '.join(common_words[:5])}] — 이 중 빠진 단어가 있다면 상품명에 추가를 검토하세요.")
            seo_actions.append(f"네이버 쇼핑은 상품명 앞 40자를 중요하게 봅니다. 핵심 키워드를 앞에, 부가 정보(용량, 수량)는 뒤에 배치하세요.")
            seo_actions.append("특수문자(★, ●, ♥)는 네이버 알고리즘에서 감점 요인입니다. 대괄호[  ]와 슬래시만 사용하세요.")
        else:
            seo_insights.append("상품명 정보를 불러올 수 없습니다.")
            if common_words:
                seo_actions.append(f"1페이지 TOP10 공통 키워드: [{', '.join(common_words[:5])}] — 상품명 작성 시 참고하세요.")

        seo_recs = [
            {"name": "SEO 최적화", "reason": "상품명·카테고리·속성값 전반을 전문가가 진단하고 최적화하여 자연 검색 노출을 극대화합니다."},
            {"name": "쇼핑검색광고 자동입찰 프로그램", "reason": "SEO 최적화와 병행하면 자연 순위 + 광고 순위 동시 노출로 CTR을 2~3배 높일 수 있습니다."},
        ]
        if not my_has_keyword:
            seo_recs.append({"name": "쇼핑검색광고", "reason": "상품명 최적화 전까지 광고로 즉시 노출을 확보하여 판매 데이터를 축적하세요."})

        strategies.append({
            "area": "상품명 SEO 최적화",
            "icon": "🔍",
            "severity": "high" if not my_has_keyword else "low",
            "insights": seo_insights,
            "actions": seo_actions,
            "recommendations": seo_recs,
        })

        # ── 전략 3: 경쟁 환경 & 차별화 방향 ──
        comp_insights = []
        comp_actions = []
        if top_brands:
            brand_names = ', '.join([f"{b[0]}({b[1]}개)" for b in top_brands])
            comp_insights.append(f"상위 노출 브랜드: {brand_names}")
            if brand_concentration >= 30:
                comp_insights.append(f"상위 1개 브랜드가 {brand_concentration:.0f}%를 점유 — 브랜드 독점형 시장입니다. 정면 경쟁보다 틈새 소구가 유효합니다.")
                comp_actions.append("독점 브랜드와 다른 USP(Unique Selling Point)를 찾으세요. 예: 소량 패키지, 특수 원재료, 지역 특산, 수제/프리미엄 등")
            else:
                comp_insights.append(f"특정 브랜드 독점 없이 다양한 셀러가 경쟁 중 — 신규 진입 기회가 열려 있습니다.")
                comp_actions.append("브랜드 파워보다 '상세페이지 퀄리티'와 '리뷰 수'가 승부를 가릅니다.")

        if top_stores:
            store_names = ', '.join([s[0] for s in top_stores[:3]])
            comp_insights.append(f"주요 경쟁 스토어: {store_names}")

        if not market_ok:
            comp_insights.append("경쟁 상품 자료가 없어 카테고리 점유율은 넣지 않았습니다.")
        else:
            comp_insights.append(f"주요 카테고리: '{top_cat}' (점유율 {cat_share}%)")
        if not market_ok:
            pass
        elif cat_share >= 70:
            comp_actions.append(f"카테고리를 '{top_cat}'으로 반드시 맞추세요. 다른 카테고리 설정 시 노출 자체가 불리합니다.")
        else:
            comp_actions.append(f"'{top_cat}' 카테고리가 가장 많지만 다양한 카테고리가 공존합니다. 상품 특성에 맞는 카테고리를 선택하되, 상위 상품과 같은 카테고리면 유리합니다.")

        if rank:
            if rank <= 10:
                comp_actions.append("이미 1페이지 상위권입니다. 현재 포지션을 유지하면서 클릭률(CTR)과 전환율 개선에 집중하세요.")
            elif rank <= 40:
                target_rank = max(1, rank - 10)
                comp_actions.append(f"현재 {rank}위로 1페이지 내 위치합니다. {target_rank}위권 진입을 목표로 리뷰 확보와 판매량 부스팅이 필요합니다.")
            else:
                comp_actions.append(f"현재 {rank}위(1페이지 밖)입니다. 네이버 쇼핑 광고(파워링크/쇼핑검색광고)로 초기 노출을 확보한 뒤, 판매 실적으로 자연 순위를 끌어올리는 2단계 전략을 추천합니다.")
        elif not market_ok:
            # 순위를 못 잰 것이지 「노출 안 됨」이 아니다
            comp_insights.append("순위를 재지 못해 순위 기반 조언은 넣지 않았습니다.")
        else:
            comp_actions.append("검색 결과에 노출되지 않고 있습니다. 네이버 쇼핑 광고 집행 + 상품명 최적화를 동시에 진행해 초기 데이터를 쌓으세요.")

        comp_recs = []
        if not rank or rank > 40:
            comp_recs = [
                {"name": "쇼핑검색광고", "reason": "1페이지 밖이라면 광고가 가장 빠른 노출 확보 수단입니다. 초기 판매 실적을 쌓아 자연 순위를 끌어올리세요."},
                {"name": "외부 플랫폼 광고", "reason": "쿠팡·토스·당근 등 외부 채널로 유입 경로를 다변화하면 네이버 의존도를 낮추고 총 매출을 키울 수 있습니다."},
                {"name": "성과형 디스플레이 광고", "reason": "네이버 메인·서브 지면에 배너 노출로 브랜드 인지도와 스토어 유입을 동시에 확보합니다."},
            ]
        elif rank > 10:
            comp_recs = [
                {"name": "쇼핑검색광고 자동입찰 프로그램", "reason": "자동입찰로 효율적인 광고비 운용 + 상위 노출을 유지하여 자연 순위 상승을 가속화합니다."},
                {"name": "외부 매체 광고", "reason": "모비온·구글GDN·메타광고로 리타겟팅하면 이탈 고객을 재유입하여 전환율을 높입니다."},
                {"name": "픽셀 설치", "reason": "고객 모수를 확보하면 리타겟팅 광고의 정확도가 올라가 광고 효율이 크게 개선됩니다."},
            ]
        else:
            comp_recs = [
                {"name": "언론 기사", "reason": "상위권 유지 단계에서는 뉴스 기사 배포로 브랜드 신뢰도를 강화하여 경쟁사와 격차를 벌리세요."},
                {"name": "올해의 시상·수상·선정 상패", "reason": "수상 이력 확보 시 썸네일·상세페이지에 배치하면 클릭률과 전환율 모두 상승합니다."},
                {"name": "SNS 영상 광고", "reason": "유튜브·인스타그램 영상으로 브랜드 팬층을 확보하면 자연 검색량 자체가 증가합니다."},
            ]

        strategies.append({
            "area": "경쟁 환경 & 차별화 방향",
            "icon": "⚔️",
            "severity": ("medium" if not market_ok else "high") if not rank else ("high" if rank > 40 else "medium" if rank > 10 else "low"),
            "insights": comp_insights,
            "actions": comp_actions,
            "recommendations": comp_recs,
        })

        # ── 전략 4: 전환율 극대화 (상세페이지 & 리뷰) ──
        conv_insights = []
        conv_actions = []
        if rank and rank <= 40:
            conv_insights.append(f"1페이지에 노출되고 있으나, 노출 → 클릭 → 구매 전환 파이프라인에서 각 단계의 이탈을 최소화해야 합니다.")
        else:
            conv_insights.append("노출이 확보되면 전환율이 매출을 결정합니다. 미리 상세페이지와 리뷰를 준비해두세요.")

        conv_actions.append("썸네일 최적화: 1페이지 경쟁 상품과 나란히 놓고 비교해보세요. 흰 배경 + 제품 클로즈업 + 핵심 문구 1줄이 클릭률이 가장 높습니다.")
        conv_actions.append("상세페이지 첫 3스크롤이 구매를 결정합니다. ①핵심 베네핏 ②사용 후기/인증 ③스펙 비교표 순서로 구성하세요.")
        conv_actions.append("리뷰 30개 이상이 전환율 임계점입니다. 초기에 '포토리뷰 이벤트'로 빠르게 확보하세요. 텍스트 리뷰보다 포토리뷰가 2.3배 전환에 기여합니다.")
        conv_actions.append("구매 결정 장벽을 낮추세요: '100% 환불 보장', '무료 교환', '당일 출고' 문구가 전환율을 평균 15~25% 높입니다.")

        conv_recs = [
            {"name": "체험단 마케팅", "reason": "실사용 포토리뷰가 누적되면 상세페이지 체류 시간과 구매 전환율이 동시에 상승합니다."},
            {"name": "고객 참여형 이벤트", "reason": "리뷰 이벤트로 포토리뷰 30개 이상을 빠르게 확보하세요. 전환율 임계점을 돌파하는 가장 효율적인 방법입니다."},
            {"name": "CPA 리워드 마케팅", "reason": "구매 완료 시 리워드를 제공하면 초기 판매 건수를 빠르게 확보하고 리뷰도 동시에 쌓을 수 있습니다."},
            {"name": "픽셀 설치", "reason": "방문 고객 데이터를 수집하면 리타겟팅 광고로 이탈 고객을 재전환할 수 있어 전환율이 크게 개선됩니다."},
        ]

        strategies.append({
            "area": "전환율 극대화 전략",
            "icon": "🎯",
            "severity": "medium",
            "insights": conv_insights,
            "actions": conv_actions,
            "recommendations": conv_recs,
        })

        # ── 전략 5: 실행 로드맵 (즉시/1주/1개월) ──
        roadmap_actions = []
        # 즉시
        immediate = []
        if not my_has_keyword:
            immediate.append(f"상품명에 '{req.keyword}' 키워드 추가")
        if my_price > 0 and avg_price > 0 and my_price / avg_price > 1.2:
            immediate.append("첫구매 쿠폰 또는 할인 이벤트 설정")
        immediate.append("썸네일 이미지 경쟁사 대비 점검 및 개선")
        immediate.append("배송 정보(당일출고, 무료배송) 확인 및 강조")
        roadmap_actions.append(f"[즉시 실행] {' / '.join(immediate)}")

        # 1주 내
        week1 = ["포토리뷰 이벤트 기획 및 시작", "상세페이지 상단 3스크롤 리뉴얼"]
        if not rank or rank > 40:
            week1.append("네이버 쇼핑검색광고 세팅 (일예산 3~5만원 권장)")
        roadmap_actions.append(f"[1주 내] {' / '.join(week1)}")

        # 1개월 내
        month1 = ["리뷰 30개 이상 확보 목표", "검색 순위 변동 모니터링 (본 도구 활용)"]
        if rank and rank <= 40:
            month1.append(f"목표 순위: {max(1, rank-10)}위권 진입")
        else:
            month1.append("목표: 1페이지(40위 이내) 진입")
        roadmap_actions.append(f"[1개월 내] {' / '.join(month1)}")

        roadmap_recs = []
        if not rank or rank > 40:
            roadmap_recs = [
                {"name": "쇼핑검색광고", "reason": ("[즉시] 1페이지 미노출 상태에서 가장 빠르게 노출을 확보하는 핵심 수단입니다."
                                                    if market_ok else "[즉시] 노출을 가장 빠르게 확보하는 핵심 수단입니다.")},
                {"name": "체험단 마케팅", "reason": "[1주 내] 리뷰 0건에서 시작한다면, 체험단으로 포토리뷰 10~20개를 2주 내 확보하세요."},
                {"name": "SEO 최적화", "reason": "[즉시~1주] 상품명·카테고리·속성 최적화는 모든 전략의 기반입니다. 가장 먼저 진행하세요."},
                {"name": "마케팅 메세지", "reason": "[1개월] 구매 고객에게 재구매·리뷰 유도 메세지를 발송하여 지속 성장 구조를 만드세요."},
            ]
        elif rank > 10:
            roadmap_recs = [
                {"name": "쇼핑검색광고 자동입찰 프로그램", "reason": "[즉시] 효율적 입찰로 광고비를 절감하면서 상위 노출을 유지하세요."},
                {"name": "고객 참여형 이벤트", "reason": "[1주 내] 리뷰 이벤트로 전환율 임계점(30개)을 돌파하세요."},
                {"name": "외부 매체 광고", "reason": "[1개월] 리타겟팅으로 이탈 고객을 재유입하여 매출을 극대화하세요."},
            ]
        else:
            roadmap_recs = [
                {"name": "SNS 영상 광고", "reason": "[1주 내] 상위권 유지 중이므로 브랜드 인지도를 키워 자연 검색량을 늘리세요."},
                {"name": "언론 기사", "reason": "[1개월] 뉴스 기사로 브랜드 권위를 확보하면 경쟁사 진입 장벽이 됩니다."},
                {"name": "올해의 시상·수상·선정 상패", "reason": "[1개월] 수상 배지를 썸네일에 표시하면 CTR이 평균 20% 이상 상승합니다."},
            ]

        strategies.append({
            "area": "실행 로드맵",
            "icon": "📋",
            "severity": "info",
            "insights": [
                f"'{req.keyword}' 키워드로 1페이지 진입/상위권 달성을 위한 단계별 실행 계획입니다.",
                "각 단계를 순서대로 실행하면 가장 효율적으로 순위를 개선할 수 있습니다."
            ],
            "actions": roadmap_actions,
            "recommendations": roadmap_recs,
        })

        # 전체 종합 점수 계산
        score = 50
        if rank:
            if rank <= 10:
                score += 30
            elif rank <= 40:
                score += 15
            elif rank <= 100:
                score += 5
        if my_has_keyword:
            score += 10
        if my_price > 0 and avg_price > 0 and my_price <= avg_price:
            score += 10
        score = min(score, 100)
        if not market_ok:
            # 50 은 자료 없이 붙는 시작값이다 — 「계산 불가」(None)로 낸다(대표 ②ⓐ). 소비처는 None 을 견딘다
            # (화면 3곳 · proposal_facts.to_int). 자료가 있으면 종전 점수 그대로.
            score = None

        return {
            "success": True,
            "data": {
                "keyword": req.keyword,
                "product_url": req.product_url,
                "product_info": product_info,
                # 쇼핑 시장 자료가 있었는가(2026-11-16 가산) — 화면·자동 보고서가 「자료 없음」 문구를 고른다
                "market_data_available": market_ok,
                "ranking": {
                    "current_rank": rank,
                    "page_number": page,
                    "total_searched": len(page1_products),
                    # 순위를 실제로 찾아본 깊이(2026-12-14 가산) — 「몇 위 안에서 못 찾았는지」를 제안서에 적는다
                    "searched_depth": len(all_products),
                    "is_on_page1": rank is not None and rank <= 40,
                },
                "competitor_comparison": {
                    "items": competitor_comparison,
                    "stats": {
                        "avg_price": avg_price,
                        "min_price": min_price,
                        "max_price": max_price,
                        "avg_name_length": avg_name_length,
                        "keyword_in_name_ratio": keyword_in_name_ratio,
                    },
                },
                "entry_strategy": {
                    "overall_score": score,
                    "strategies": strategies,
                },
                "analyzed_at": datetime.now().isoformat(),
            }
        }
    except Exception as e:
        logger.error(f"광고주 분석 실패: {e}")
        raise HTTPException(status_code=500, detail="광고주 분석 중 오류가 발생했습니다.")


@app.post("/api/advertiser/analyze")
def advertiser_analyze(req: AdvertiserAnalysisRequest, current_user: dict = Depends(get_current_user)):
    """광고주 맞춤 분석 리포트 (인증 필수) — 공용 함수 위임"""
    return compute_advertiser_report(req.keyword, req.product_url)


# --- AI 피드백 통합 (1회 호출) ---
class AiFeedbackAllRequest(BaseModel):
    keyword: str
    sections: Dict[str, Any]  # {"volume": {...}, "competition": {...}, ...}
    client_name: Optional[str] = ""
    client_id: Optional[int] = 0
    call_type: Optional[str] = "manual"
    vertical: Optional[str] = "shopping"   # "place" 면 플레이스 페르소나 프롬프트/섹션 사용

@app.post("/api/ai/feedback-all")
async def ai_feedback_all(req: AiFeedbackAllRequest, current_user: dict = Depends(get_current_user)):
    """Claude AI 기반 통합 분석 피드백 — 전 섹션을 1회 API 호출로 생성"""
    try:
        import anthropic, json

        api_key = os.getenv("ANTHROPIC_API_KEY", "")
        if not api_key:
            return {"success": False, "error": "ANTHROPIC_API_KEY가 설정되지 않았습니다."}

        client = anthropic.Anthropic(api_key=api_key)

        if (req.vertical or "shopping") == "place":
            section_labels = dict(place_crawler.PLACE_AI_SECTION_LABELS)
        else:
            section_labels = {
                "volume": ("검색량 분석", "PC/모바일 검색 비율, CTR, CPC 효율성을 수치로 분석하고 광고 vs SEO 투자 판단 근거를 제시하세요."),
                "market": ("시장 규모", "월 거래액, 마진율, BEP 시나리오를 분석하세요."),
                "competition": ("경쟁강도", "상품 수 대비 검색량, 브랜드 비율을 분석하세요. 목표는 내 순위 상태에 맞게 — 상위권(1~10위)이면 순위 방어·1위 추격·리뷰 격차 해소, 하위권이면 1페이지 진입 — 로 제시하세요."),
                "related": ("연관 키워드", "구매의도/정보탐색/브랜드 키워드를 분류하고 공략 우선순위와 활용법을 제시하세요."),
                "trend": ("키워드 트렌드", "시즌성, 성장 추세를 분석하고 광고/재고/SEO 최적 타이밍을 제시하세요."),
                "golden": ("골든 키워드", "검색량 대비 경쟁도가 낮은 키워드 우선순위와 상품명 최적화 예시를 제시하세요."),
                "competitor": ("경쟁사 비교", "경쟁사 가격/리뷰/상품명을 비교하고 차별화 전략을 제시하세요."),
                "sales": ("판매량 추정", "순위별 매출 시나리오와 투자 대비 수익률(ROAS)을 분석하세요."),
                "strategy": ("진입 전략", "가격/상품명/카테고리/리뷰별 개선 우선순위와 1주~3개월 실행 계획을 제시하세요."),
            }

        # 데이터가 있는 섹션만 프롬프트에 포함
        section_blocks = []
        for sec_key, sec_data in req.sections.items():
            if sec_data is None:
                continue
            label_info = section_labels.get(sec_key)
            if not label_info:
                continue
            label, instruction = label_info
            data_str = json.dumps(sec_data, ensure_ascii=False, default=str)
            # 1500자는 카테고리·수치 등 핵심 필드가 잘려 AI가 빈칸을 추측(환각)하는 원인 → 4000자로 완화
            if len(data_str) > 4000:
                data_str = data_str[:4000] + "...(생략)"
            section_blocks.append(f"[{label}]\n데이터: {data_str}\n분석 지시: {instruction}")

        if not section_blocks:
            return {"success": False, "error": "분석할 데이터가 없습니다."}

        combined_data = "\n\n---\n\n".join(section_blocks)

        # R5: 자기상태·시즌·리뷰격차는 '피드백 섹션'이 아니라 전 섹션 판단의 '컨텍스트'로 주입.
        #     (section_labels에 없어 위 루프에서 제외됨 → 여기서 명시적으로 앞단에 붙인다)
        _ctx_bits = []
        _ms = req.sections.get("mystatus")
        if isinstance(_ms, dict) and (_ms.get("myRank") is not None or _ms.get("myActualReviews") is not None):
            _ctx_bits.append(f"[내 상품 현황(반드시 반영)] {json.dumps(_ms, ensure_ascii=False, default=str)} "
                             f"— isDefender=true면 '신규 진입'이 아니라 '상위권 방어·1위 추격·리뷰 격차 해소' 관점으로 작성.")
        _sea = req.sections.get("season")
        if isinstance(_sea, dict):
            _ctx_bits.append(f"[시즌·월별 트렌드(반드시 인용)] {json.dumps(_sea, ensure_ascii=False, default=str)[:1500]} "
                             f"— 데이터에 트렌드/시즌이 있으므로 '데이터 없음'이라 말하지 말 것. 비수기면 낮은 수치는 비수기 탓임을 명시.")
        # 쇼핑 1페이지 자료가 없을 때(2026-11-05 수집 쉼 뒤) — 화면이 marketMissing 을 보낸다.
        #   AI 가 빈 경쟁·가격 칸을 0 으로 읽거나 지어내지 않게 미리 일러 둔다.
        if req.sections.get("marketMissing"):
            _ctx_bits.append("[경쟁 상품 자료 없음(반드시 반영)] 이번 분석에는 쇼핑 1페이지 경쟁 상품 자료가 없습니다. "
                             "경쟁 상품 수·가격·리뷰·판매량·순위를 추측하거나 0으로 단정하지 말고, "
                             "검색량·키워드·광고 경쟁 자료만으로 작성하세요. 자료가 없는 것을 오류나 고장으로 표현하지 마세요.")
        _rev = req.sections.get("review")
        if isinstance(_rev, dict):
            _ctx_bits.append(f"[리뷰 격차] {json.dumps(_rev, ensure_ascii=False, default=str)[:800]}")
        _context_block = ("\n\n".join(_ctx_bits) + "\n\n---\n\n") if _ctx_bits else ""

        if (req.vertical or "shopping") == "place":
            system_prompt = place_crawler.PLACE_AI_SYSTEM_PROMPT
        else:
            system_prompt = """당신은 메타아이앤씨(METAINC) 시니어 네이버 쇼핑 마케팅 컨설턴트입니다.
네이버 쇼핑 알고리즘(적합도·인기도·신뢰도)에 정통합니다.

작성 원칙:
- 광고주에게 1:1로 브리핑하듯 자연스러운 대화체로 작성하세요.
- 각 섹션별로 [섹션명] 구분자를 사용하되, 내용은 자연스럽게 서술하세요.
- 반드시 데이터 수치를 인용하며, 근거 없는 추상적 표현은 쓰지 마세요.
- 아이콘, 이모지, 특수기호(**, ##)는 사용하지 마세요.
- 각 섹션은 5~8줄 내외로, 현황→핵심 이슈→실행 전략 흐름으로 작성하세요.
- 마지막에 'METAINC 종합 인사이트'로 전체 요약과 핵심 액션 3가지를 짧게 정리하세요.

[사실성 규칙 — 반드시 준수]
- 제공된 데이터에 있는 사실·수치만 사용하세요. 데이터에 없는 내용을 지어내거나 단정하지 마세요.
- 카테고리·업종은 데이터에 명시된 값만 그대로 쓰고, 추측으로 다른 카테고리(예: 건강/뷰티/식품 등)를 섞거나 바꾸지 마세요. (예: 데이터가 '가구>소파'면 식품·건강 등을 언급하지 마세요.)
- 광고주의 운영 방식(매일 소재 제작, 메시지 마케팅 등)이나 외부 플랫폼·서비스(당근비즈니스/당근마켓, 쿠팡, 토스 등)는 데이터로 확인되지 않으면 언급하지 마세요. 특히 그 서비스의 성격(온라인/오프라인/지역기반 등)을 임의로 단정하지 마세요.
- 값이 0이거나 비어있는 항목(리뷰수, 평점, 판매가 등)은 '데이터 미수집(확인 필요)'으로 표현하고, 0을 실제 수치처럼 단정하지 마세요.
- 매출·판매량 등 '추정' 항목은 단정적 단일 숫자로 쓰지 말고, 데이터에 범위(예: estimatedMonthlyRange, estRevenueRange, revenueRange)가 있으면 그 범위로, 없으면 '약 N(추정)'처럼 추정임을 명시하세요. 추정 전환율은 가정값이며 실제와 다를 수 있음을 한 번 언급하세요.

[상태 인지 규칙 — 신규 진입자 vs 상위권 방어자 구분]
- 데이터의 mystatus(내 상품 현재 순위·실측 리뷰수·SEO점수)를 반드시 먼저 확인하세요.
- 내 상품이 이미 상위권(순위 1~10위)이거나 실측 리뷰가 상당수(예: 100건 이상)면, 이 광고주는 '신규 진입자'가 아니라 '상위권 방어자'입니다. 이 경우 '신규 진입', '1페이지 진입', '리뷰 N건 목표(현재 리뷰수보다 적은 값)', '진입 점수' 같은 표현을 절대 쓰지 마세요.
- 방어자에게는 '현 순위 방어·상위(1위) 추격', '경쟁사 대비 리뷰 격차 해소(현재 X건 → 상위 평균 Y건)', '성수기 선점', '객단가·재구매 강화' 관점으로 서술하세요.
- 리뷰 목표는 하드코딩 숫자가 아니라 데이터의 실측 리뷰수와 경쟁 평균의 격차를 근거로 제시하세요.
- 시즌/월별 지수 데이터가 있으면 반드시 인용하고 '데이터에 트렌드가 없다'고 말하지 마세요. 분석 시점이 비수기(현재 지수가 연중 최고 대비 낮음)면 낮은 수치는 비수기 때문임을 명시하고, 성수기 대비 선점 준비 관점으로 조언하세요."""

        # ★502 방지: 동기 Claude 호출을 별도 스레드로 실행해 이벤트 루프(워커 하트비트)를
        #  막지 않음. 이렇게 하면 생성이 길어져도 gunicorn 120s 타임아웃에 워커가 죽지 않음.
        import asyncio
        user_content = f"""키워드 '{req.keyword}'에 대한 전체 분석 데이터입니다.
각 섹션별로 분석 피드백을 작성해주세요.

{_context_block}{combined_data}

각 섹션을 [섹션명] 형태로 구분하여, 광고주 브리핑 형식으로 작성하세요."""

        def _call_claude():
            return client.messages.create(
                model="claude-sonnet-4-6",
                # 여러 섹션 + 마지막 'METAINC 종합 인사이트'까지 한 번에 생성하므로
                # 4000 토큰으로는 마지막 요약이 잘리는 사례가 있어 상향(8000).
                # max_tokens는 실제 생성된 토큰만 과금되어 비용 영향은 최소.
                max_tokens=8000,
                messages=[{"role": "user", "content": user_content}],
                system=system_prompt
            )

        message = await asyncio.to_thread(_call_claude)

        # 출력이 토큰 한도로 잘린 경우 감지 (인사이트가 중간에 끊기는 문제 추적용)
        if getattr(message, "stop_reason", None) == "max_tokens":
            logger.warning(
                f"[feedback-all] 응답이 max_tokens 한도로 잘렸습니다 "
                f"(keyword='{req.keyword}', output_tokens={getattr(message.usage, 'output_tokens', '?')}). "
                f"max_tokens 추가 상향을 검토하세요."
            )

        full_text = message.content[0].text if message.content else ""

        # API 사용량 로깅 (v3.9.13)
        try:
            from database import save_api_usage_log
            usage = message.usage  # input_tokens, output_tokens
            inp_tok = getattr(usage, 'input_tokens', 0)
            out_tok = getattr(usage, 'output_tokens', 0)
            cost = (inp_tok * 3 + out_tok * 15) / 1_000_000  # Sonnet 4 pricing
            save_api_usage_log(
                endpoint="feedback-all",
                keyword=req.keyword,
                client_name=getattr(req, 'client_name', '') or '',
                client_id=getattr(req, 'client_id', 0) or 0,
                call_type=getattr(req, 'call_type', 'manual') or 'manual',
                model="claude-sonnet-4-6",
                input_tokens=inp_tok,
                output_tokens=out_tok,
                cost_usd=cost,
                user_id=current_user.get("id", 0),
                status="success"
            )
        except Exception as log_err:
            logger.warning(f"API 사용량 로깅 실패 (무시): {log_err}")

        # 섹션별로 분리하여 반환
        import re
        feedback_dict = {}
        # [섹션명] 패턴으로 분리
        parts = re.split(r'\[([^\]]+)\]', full_text)
        # parts[0]은 첫 구분자 이전 텍스트 (보통 빈 문자열)
        # parts[1]=섹션명, parts[2]=내용, parts[3]=섹션명, parts[4]=내용, ...
        label_to_key = {v[0]: k for k, v in section_labels.items()}
        label_to_key["METAINC 종합 인사이트"] = "summary"
        for i in range(1, len(parts) - 1, 2):
            sec_name = parts[i].strip()
            sec_content = parts[i + 1].strip() if i + 1 < len(parts) else ""
            matched_key = label_to_key.get(sec_name, sec_name)
            feedback_dict[matched_key] = sec_content

        # 파싱 실패 시 전체 텍스트를 summary로 반환
        if not feedback_dict:
            feedback_dict["summary"] = full_text

        return {
            "success": True,
            "data": {
                "keyword": req.keyword,
                "feedbacks": feedback_dict,
                "full_text": full_text,
                "generated_at": datetime.now().isoformat()
            }
        }
    except ImportError:
        return {"success": False, "error": "anthropic 패키지가 설치되지 않았습니다. pip install anthropic"}
    except Exception as e:
        logger.error(f"AI 통합 피드백 생성 실패: {e}")
        # 실패도 로깅
        try:
            from database import save_api_usage_log
            save_api_usage_log(
                endpoint="feedback-all", keyword=req.keyword,
                model="claude-sonnet-4-6",
                user_id=current_user.get("id", 0),
                status="error", error_message=str(e)[:200]  # 내부 로그용
            )
        except Exception:
            pass
        return {"success": False, "error": "AI 통합 피드백 생성 중 오류가 발생했습니다."}


# --- API 사용량 조회 (superadmin 전용, v3.9.13) ---
@app.get("/api/admin/api-usage")
def get_api_usage(current_user: dict = Depends(get_current_user)):
    """API 사용량 대시보드 데이터 — superadmin 전용"""
    if current_user.get("role") != "superadmin":
        raise HTTPException(status_code=403, detail="접근 권한이 없습니다.")
    try:
        from database import get_api_usage_summary
        data = get_api_usage_summary(days=30)
        try:
            # 검색 API 자체 계측(호출 다이어트 2026-07) — 일일 25,000 한도 대비 현황
            from naver_crawler import get_search_api_usage_today
            data["searchApiToday"] = get_search_api_usage_today()
        except Exception:
            pass
        return {"success": True, "data": data}
    except Exception as e:
        logger.error(f"API 사용량 조회 실패: {e}")
        return {"success": False, "error": "API 사용량 조회 중 오류가 발생했습니다."}


_NAVER_PROBE_CACHE = {"at": 0.0, "data": None}

@app.get("/api/diag/naver-probe")
def naver_probe():
    """네이버 검색 API 생사 진단 — 읽기 전용·일시 진단용.

    2026-07-31 '네이버 검색 > 쇼핑 API 종료' 공지 이후 순위 추적이 전부 '미노출'로
    나오는 원인을 서버에서 직접 확인하기 위한 임시 엔드포인트다.
    같은 키로 쇼핑(shop)과 블로그(blog)를 1회씩 호출해 비교한다
    — 쇼핑만 실패하면 종료 확정, 둘 다 실패하면 키·쿼터 등 계정 문제다.

    · 인증 없음: 진단자가 바로 열어봐야 하므로. 대신 아래를 지킨다.
      - 키·토큰·업체 정보 등 비밀값은 응답에 넣지 않는다(상태코드·건수·판정만).
      - 5분 캐시로 호출을 묶어 쿼터 낭비·외부 남용을 막는다(최악 576회/일 << 25,000).
      - 파라미터를 받지 않아 임의 검색 통로로 쓰일 수 없다.
    · 원인 확정 후 제거 예정.
    """
    import requests, json, re  # main.py 전역에 없어 함수 안에서 가져온다(진단 전용)
    from naver_crawler import NAVER_CLIENT_ID, NAVER_CLIENT_SECRET

    now = time.time()
    if _NAVER_PROBE_CACHE["data"] and (now - _NAVER_PROBE_CACHE["at"]) < 300:
        return {"success": True, "cached": True, "data": _NAVER_PROBE_CACHE["data"]}

    out = {"checkedAt": datetime.now().isoformat(),
           "keyConfigured": bool(NAVER_CLIENT_ID and NAVER_CLIENT_SECRET),
           "probes": {}}
    headers = {"X-Naver-Client-Id": NAVER_CLIENT_ID, "X-Naver-Client-Secret": NAVER_CLIENT_SECRET}
    for label, path in (("shop", "shop.json"), ("blog", "blog.json")):
        try:
            r = requests.get(f"https://openapi.naver.com/v1/search/{path}",
                             params={"query": "홍삼", "display": 1}, headers=headers, timeout=10)
            info = {"status": r.status_code, "total": None, "errorCode": None, "errorMessage": None}
            try:
                j = r.json()
                info["total"] = j.get("total")
                info["errorCode"] = j.get("errorCode")
                info["errorMessage"] = j.get("errorMessage")
            except Exception:
                pass
            out["probes"][label] = info
        except Exception as e:
            out["probes"][label] = {"status": None, "errorMessage": str(e)[:200]}

    # 검색광고 API(searchad — 검색량·연관키워드) 실호출 확인: 전수조사에서 유일한 '확인불가' 항목.
    # 1콜 소모(무해)·5분 캐시 안에서만. 실패해도 다른 진단은 그대로.
    try:
        from naver_crawler import get_keyword_volume
        _v = get_keyword_volume(["홍삼"])
        out["probes"]["searchad"] = {
            "ok": bool(_v), "rows": len(_v or []),
            "sampleVolume": (_v[0].get("monthlyPcQcCnt") if _v else None),
        }
    except Exception as _e:
        out["probes"]["searchad"] = {"ok": False, "errorMessage": str(_e)[:200]}

    # 최근 5일 순위 기록 통계 — '배치가 수집분을 실제로 소비해 순위를 기록했는가'를
    # 외부에서 확인하는 계기판(읽기 전용). 8/1~3 처럼 미노출 100% 면 파이프라인 이상.
    try:
        import sqlite3 as _sq3
        from client_dashboard import DB_PATH as _CD_DB3
        _c3 = _sq3.connect(_CD_DB3, timeout=10)
        _c3.row_factory = _sq3.Row
        out["rankDays"] = [dict(r) for r in _c3.execute("""
            SELECT substr(checked_at,1,10) AS d, COUNT(*) AS total,
                   SUM(CASE WHEN rank_position IS NULL THEN 1 ELSE 0 END) AS no_rank
            FROM client_rank_history
            WHERE checked_at >= date('now','localtime','-4 day')
            GROUP BY d ORDER BY d
        """).fetchall()]
        _c3.close()
    except Exception as _e:
        out["rankDays"] = {"error": str(_e)[:150]}

    # 추적 상품 스토어명 슬러그 계기 — 자가치유(2026-08-04 직원 신고 대응) 진행 관측용.
    # 슬러그 = URL에서 뽑은 스토어 아이디가 store_name 에 그대로 남은 상태. 개수만 노출(업체 정보 없음).
    try:
        import sqlite3 as _sq4
        from naver_crawler import extract_store_name_from_url as _esn
        from database import DB_PATH as _DB4
        _c4 = _sq4.connect(_DB4, timeout=5)
        _c4.row_factory = _sq4.Row
        _tot = _slugged = _empty = 0
        for _r in _c4.execute("SELECT product_url, store_name FROM tracked_products"):
            _tot += 1
            _st = (_r["store_name"] or "").strip()
            if not _st:
                _empty += 1
            elif _st.lower() == ((_esn(_r["product_url"] or "") or "").strip().lower()):
                _slugged += 1
        _c4.close()
        out["storeNameHeal"] = {"total": _tot, "slug": _slugged, "empty": _empty}
    except Exception as _e:
        out["storeNameHeal"] = {"error": str(_e)[:150]}

    sh, bl = out["probes"].get("shop", {}), out["probes"].get("blog", {})
    if sh.get("status") == 200 and (sh.get("total") or 0) > 0:
        out["verdict"] = "쇼핑 API 정상 — 미노출 원인은 다른 곳(순위 판정·상품 매칭 등)"
    elif bl.get("status") == 200 and sh.get("status") != 200:
        out["verdict"] = "쇼핑 API만 실패 — 서비스 종료로 확정 (같은 키로 블로그는 정상)"
    elif bl.get("status") != 200 and sh.get("status") != 200:
        out["verdict"] = "둘 다 실패 — 키 만료·쿼터 소진 등 계정 문제 가능성"
    else:
        out["verdict"] = "판정 불가 — probes 원문 확인 필요"

    # ── 대체 경로(크롤링) 실현 가능성 진단 ──
    # 공식 API가 사라진 이상 순위 산출은 검색 결과 크롤링뿐이라, 서버에서 실제로
    # 가져와지는지 후보별로 1회씩 확인한다. 상품 개수까지 세어 '접속만 되는' 경우와 구분.
    def _probe_crawl(label, url, via_bee=False):
        try:
            if via_bee:
                from naver_crawler import _fetch_via_scrapingbee, SCRAPINGBEE_API_KEY
                if not SCRAPINGBEE_API_KEY:
                    return {"ok": False, "note": "ScrapingBee 키 미설정"}
                body = _fetch_via_scrapingbee(url, render_js=False, stealth=True) or ""
                status = 200 if body else None
            else:
                from naver_crawler import _get_realistic_headers
                r = requests.get(url, headers=_get_realistic_headers(
                    referer="https://search.shopping.naver.com/"), timeout=15)
                status, body = r.status_code, (r.text or "")
            n = None
            try:
                if body.lstrip()[:1] in "{[":
                    j = json.loads(body)
                    for key in ("shoppingResult", "products"):
                        node = j.get(key) if isinstance(j, dict) else None
                        if isinstance(node, dict) and isinstance(node.get("products"), list):
                            n = len(node["products"]); break
                        if isinstance(node, list):
                            n = len(node); break
                elif "__NEXT_DATA__" in body:
                    n = body.count('"productTitle"') or body.count('"mallName"')
            except Exception:
                pass
            return {"ok": bool(body) and status == 200, "status": status,
                    "bytes": len(body), "productsParsed": n,
                    "blocked": bool(re.search(r"captcha|자동입력|비정상적", body[:4000], re.I)) if body else None}
        except Exception as e:
            return {"ok": False, "error": str(e)[:160]}

    q = "%ED%99%8D%EC%82%BC"  # 홍삼
    out["crawlProbes"] = {
        "searchJsonApi": _probe_crawl("json",
            f"https://search.shopping.naver.com/api/search/all?sort=rel&pagingIndex=1&pagingSize=40&query={q}"),
        "searchHtml": _probe_crawl("html",
            f"https://search.shopping.naver.com/search/all?query={q}"),
    }

    # ScrapingBee 는 위 헬퍼(_fetch_via_scrapingbee)가 HTML 응답만 수용하도록 돼 있어
    # JSON API 주소로는 성공해도 버려진다 → 여기서는 ScrapingBee 를 직접 호출해
    # 상태코드·에러헤더·남은 크레딧까지 그대로 본다(되살릴 수 있는지 판단용).
    def _probe_bee(url, stealth=True):
        try:
            from naver_crawler import SCRAPINGBEE_API_KEY, SCRAPINGBEE_API_URL
            if not SCRAPINGBEE_API_KEY:
                return {"ok": False, "note": "ScrapingBee 키 미설정"}
            params = {"api_key": SCRAPINGBEE_API_KEY, "url": url, "render_js": "false",
                      "block_resources": "false", "country_code": "kr",
                      "transparent_status_code": "true"}
            params["stealth_proxy" if stealth else "premium_proxy"] = "true"
            r = requests.get(SCRAPINGBEE_API_URL, params=params, timeout=90)
            body = r.text or ""
            n = None
            try:
                if body.lstrip()[:1] in "{[":
                    j = json.loads(body)
                    node = j.get("shoppingResult") if isinstance(j, dict) else None
                    if isinstance(node, dict) and isinstance(node.get("products"), list):
                        n = len(node["products"])
            except Exception:
                pass
            return {"ok": r.status_code == 200 and bool(body),
                    "status": r.status_code, "bytes": len(body), "productsParsed": n,
                    "spbError": r.headers.get("Spb-error-code") or r.headers.get("Spb-error"),
                    "creditsLeft": r.headers.get("Spb-remaining-api-calls") or r.headers.get("Spb-remaining-calls"),
                    "cost": r.headers.get("Spb-cost"),
                    "bodyHead": body[:200]}
        except Exception as e:
            return {"ok": False, "error": str(e)[:200]}

    # 비용을 좌우하는 두 변수를 실측한다.
    #  ① 프록시 등급: stealth 75크레딧 vs premium 25크레딧 — premium 이 통하면 비용 1/3
    #  ② 페이지당 개수: 40 vs 80 — 80이 통하면 300위 확보에 필요한 호출이 절반
    _u = "https://search.shopping.naver.com/api/search/all?sort=rel&pagingIndex=1&pagingSize={n}&query=" + q
    out["crawlProbes"]["beeStealth40"] = _probe_bee(_u.format(n=40), stealth=True)
    out["crawlProbes"]["beePremium40"] = _probe_bee(_u.format(n=40), stealth=False)
    out["crawlProbes"]["beeStealth80"] = _probe_bee(_u.format(n=80), stealth=True)

    # 비용 산정 기준 — 실제 추적 중인 키워드 수(중복 제외)
    try:
        import sqlite3 as _sq2
        from client_dashboard import DB_PATH as _CD_DB2
        _c2 = _sq2.connect(_CD_DB2, timeout=10)
        out["trackingScale"] = {
            "distinctKeywords": _c2.execute(
                "SELECT COUNT(DISTINCT keyword) FROM client_rank_history "
                "WHERE checked_at >= date('now','localtime','-2 day')").fetchone()[0],
            "rowsPerDay": _c2.execute(
                "SELECT COUNT(*) FROM client_rank_history "
                "WHERE substr(checked_at,1,10) = date('now','localtime')").fetchone()[0],
        }
        _c2.close()
    except Exception as e:
        out["trackingScale"] = {"error": str(e)[:200]}

    # 잘못 쌓인 순위 이력(수집 실패인데 미노출로 저장된 행) 규모 — 읽기 전용 집계
    try:
        import sqlite3 as _sq
        from client_dashboard import DB_PATH as _CD_DB
        _c = _sq.connect(_CD_DB, timeout=10)
        rows = _c.execute("""
            SELECT substr(checked_at,1,10) AS d, COUNT(*) AS total,
                   SUM(CASE WHEN rank_position IS NULL THEN 1 ELSE 0 END) AS nulls
            FROM client_rank_history
            WHERE checked_at >= date('now','localtime','-7 day')
            GROUP BY d ORDER BY d
        """).fetchall()
        _c.close()
        out["rankHistoryRecent"] = [{"date": r[0], "total": r[1], "미노출": r[2]} for r in rows]
    except Exception as e:
        out["rankHistoryRecent"] = {"error": str(e)[:200]}

    _NAVER_PROBE_CACHE["at"], _NAVER_PROBE_CACHE["data"] = now, out
    return {"success": True, "cached": False, "data": out}


# ==================== 데이터랩 쇼핑인사이트 ====================

class DatalabRequest(BaseModel):
    keyword: str
    category1: str = ""
    category2: str = ""
    category3: str = ""
    related_keywords: list = []

@app.post("/api/datalab/analyze")
def datalab_analyze(req: DatalabRequest, current_user: dict = Depends(get_current_user)):
    """네이버 데이터랩 쇼핑인사이트 통합 분석 (인증 필수)"""
    try:
        result = analyze_datalab(
            keyword=req.keyword,
            category1=req.category1,
            category2=req.category2,
            category3=req.category3,
            related_keywords=[{"keyword": k} if isinstance(k, str) else k for k in req.related_keywords],
        )
        return {"success": True, "data": result}
    except Exception as e:
        logger.error(f"데이터랩 분석 실패: {e}")
        return {"success": False, "detail": "데이터랩 분석 중 오류가 발생했습니다."}


# --- 헬스체크 ---
@app.get("/api/health")
def health():
    return {"status": "ok", "version": "3.0.0", "timestamp": datetime.now().isoformat()}


if __name__ == "__main__":
    uvicorn.run("main:app", host="0.0.0.0", port=5050, reload=True)
