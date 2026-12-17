"""제안서 4쪽 — 키워드 상위 쇼핑 상품 시장 요약(읽기 전용 · 2026-12-17).

전산 추가 광고 제안서가 「이미 하는 판매자」 근거로 쓴다(판매처 수 · 브랜드 비중 ·
가격 평균/최저/최고 · 상품명에 키워드가 들어간 비율).

⚠️ 사내 수집분(collected_serp)에 **이미 있는 것만** 읽는다.
   · 외부 검색 0회 — 쇼핑 검색 API(7월 말 종료)도, 직접 크롤도 부르지 않는다.
   · 수집 요청 큐 등록 0회 — 제안서를 만들 때마다 수집 일을 늘리지 않는다.
   · 쓰기 0회 — SELECT 하나뿐.
⚠️ 수집분이 없으면 None. 빈 수집은 저장되지 않으므로(collector.upload_serp) None 은
   「상품 0개」가 아니라 「아직 수집분 없음」이다 — 부르는 쪽이 0개로 읽으면 안 된다.
⚠️ 숫자만 내보낸다. 상품명 · 판매처 이름 · 브랜드 이름 · 주소는 내보내지 않는다.
"""
import json
import logging
import sqlite3
from collections import Counter
from datetime import date, timedelta
from typing import Optional

import database

logger = logging.getLogger(__name__)

# 수집분 보관은 14일(collect_order). 시장 구도는 하루 안에 크게 바뀌지 않으므로 7일 안의
# 가장 최근 수집분을 쓰고, 수집한 날을 함께 내보내 문서가 그 날짜를 밝히게 한다.
MAX_AGE_DAYS = 7
TOP_N = 500


def _norm(text) -> str:
    """띄어쓰기 · 대소문자 무시 비교용(「생 멸치」 ↔ 「생멸치」)."""
    return "".join(str(text or "").split()).lower()


def _price(value) -> Optional[int]:
    """수집 가격 문자열('12,900') → 양의 정수. 읽을 수 없거나 0 이하면 None(평균에서 뺀다)."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value > 0 else None
    digits = "".join(ch for ch in str(value or "") if ch.isdigit())
    if not digits or len(digits) > 12:
        return None
    number = int(digits)
    return number if number > 0 else None


def _rank(product) -> int:
    rank = product.get("rank")
    return rank if isinstance(rank, int) and not isinstance(rank, bool) and rank > 0 else 10 ** 9


def _share(count: int, whole: int) -> float:
    return round(count / whole * 100, 1)


def summarize(keyword: str, products, total, collected_date: str) -> Optional[dict]:
    """수집 상품 목록 → 숫자 요약. 상품이 없으면 None."""
    items = [p for p in (products or []) if isinstance(p, dict)]
    items.sort(key=_rank)
    items = items[:TOP_N]
    if not items:
        return None
    sample = len(items)
    prices = [v for v in (_price(p.get("price")) for p in items) if v is not None]
    sellers = Counter(name for name in (str(p.get("mallName") or "").strip() for p in items) if name)
    brands = Counter(name for name in (str(p.get("brand") or "").strip() for p in items) if name)
    needle = _norm(keyword)
    with_keyword = sum(1 for p in items if needle and needle in _norm(p.get("title")))
    reported_total = total if isinstance(total, int) and not isinstance(total, bool) and total > 0 else None
    return {
        "keyword": keyword,
        "collected_date": collected_date,
        "sample": sample,
        # 네이버가 밝힌 전체 상품 수. 수집분에 없으면 None(sample 로 대신하지 않는다).
        "total": reported_total,
        "sellers": len(sellers),
        "top_seller_share": _share(max(sellers.values()), sample) if sellers else None,
        "branded_ratio": _share(sum(brands.values()), sample),
        "top_brand_share": _share(max(brands.values()), sample) if brands else None,
        "price": {
            "counted": len(prices),
            "avg": round(sum(prices) / len(prices)),
            "min": min(prices),
            "max": max(prices),
        } if prices else None,
        "keyword_in_name_ratio": _share(with_keyword, sample),
    }


def read_shopping_market(keyword: str, today: Optional[date] = None,
                         db_path: Optional[str] = None) -> Optional[dict]:
    """키워드의 최근 7일 안 수집분 하나를 읽어 요약한다. 없거나 읽을 수 없으면 None."""
    kw = (keyword or "").strip()
    if not kw:
        return None
    since = ((today or date.today()) - timedelta(days=MAX_AGE_DAYS - 1)).isoformat()
    conn = None
    try:
        conn = sqlite3.connect(db_path or database.DB_PATH, timeout=5)
        row = conn.execute(
            "SELECT total, products_json, collected_date FROM collected_serp "
            "WHERE keyword = ? AND collected_date >= ? "
            "ORDER BY collected_date DESC LIMIT 1",
            (kw, since)).fetchone()
        if not row:
            return None
        return summarize(kw, json.loads(row[1] or "[]"), row[0], row[2])
    except Exception as e:  # 표가 없거나 깨진 수집분 — 이 칸만 비우고 문서는 계속 만든다
        logger.warning(f"[시장 요약] 수집분 읽기 실패(비움): {e}")
        return None
    finally:
        if conn is not None:
            conn.close()
