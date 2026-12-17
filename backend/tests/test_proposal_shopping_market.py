"""제안서 4쪽 상위 쇼핑 상품 시장 요약 — 수집분만 읽고, 없으면 비우고, 숫자만 낸다. 네트워크 미사용."""
import ast
import hashlib
import json
import sqlite3
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
import shopping_market as sm

NOW = datetime(2026, 12, 17, 14, 0, 0)


def product(rank, title="생 멸치 1kg", mall="가게A", brand="", price="12,900"):
    return {"rank": rank, "productId": str(rank), "title": title, "link": f"https://shop.example/{rank}",
            "price": price, "mallName": mall, "brand": brand, "category1": "식품", "reviewCount": "3"}


class SummarizeTests(unittest.TestCase):
    def test_numbers_from_collected_products(self):
        products = [
            product(3, title="국산 생멸치", mall="가게B", brand="바다", price="20,000"),
            product(1, title="생 멸치 1kg", mall="가게A", brand="바다", price="10,000"),
            "깨진 줄",
            product(2, title="볶음용 멸치", mall="가게A", brand="", price=""),
            product(4, title="GENERIC 생멸치", mall="", brand="산", price=0),
        ]
        out = sm.summarize("생멸치", products, 12345, "2026-12-16 22:40:00")
        self.assertEqual(out, {
            "keyword": "생멸치", "collected_at": "2026-12-16 22:40:00", "sample": 4, "total": 12345,
            "sellers": 2, "top_seller_share": 50.0,
            "branded_ratio": 75.0, "top_brand_share": 50.0,
            "price": {"counted": 2, "avg": 15000, "min": 10000, "max": 20000},
            "keyword_in_name_ratio": 75.0,
        })

    def test_top_500_by_rank_only(self):
        products = [product(r, price="1,000") for r in range(520, 0, -1)]
        products[0]["price"] = "9,999,999"   # 520위 — 요약에 들어가면 최고가가 바뀐다
        out = sm.summarize("생멸치", products, 900, "2026-12-16 10:00:00")
        self.assertEqual(out["sample"], 500)
        self.assertEqual(out["price"]["max"], 1000)
        # 1~500위 밖 · 순위 없음만 있으면 요약하지 않는다(정렬 뒤 앞 500개가 아니다).
        outside = [product(501), product(999), dict(product(1), rank=None), dict(product(1), rank=0),
                   dict(product(1), rank=True), dict(product(1), rank="3")]
        self.assertIsNone(sm.summarize("생멸치", outside, 900, "2026-12-16 10:00:00"))
        self.assertEqual(sm.summarize("생멸치", outside + [product(7)], 900, "2026-12-16 10:00:00")["sample"], 1)

    def test_repeated_rank_is_not_trusted(self):
        self.assertIsNone(sm.summarize("생멸치", [product(1) for _ in range(501)], 9, "2026-12-16 10:00:00"))
        self.assertIsNone(sm.summarize("생멸치", [product(1), product(2), product(2, mall="가게B")], 9,
                                       "2026-12-16 10:00:00"))
        # 범위 밖 순위가 겹치는 것은 상관없다(어차피 뺀다).
        self.assertEqual(sm.summarize("생멸치", [product(1), product(600), product(600)], 9,
                                      "2026-12-16 10:00:00")["sample"], 1)

    def test_only_won_prices_count(self):
        bad = ["-20", "1.5", "10~20", "0", "012", "1,2345", "12,90", "약 1,000", "", None, True, -5, 1.5, 0]
        good = ["12,900원", " 12900 ", "1,000,000", 5000]
        products = [product(i + 1, price=v) for i, v in enumerate(bad + good)]
        price = sm.summarize("생멸치", products, 0, "2026-12-16 10:00:00")["price"]
        self.assertEqual(price, {"counted": 4, "avg": round((12900 + 12900 + 1000000 + 5000) / 4),
                                 "min": 5000, "max": 1000000})

    def test_missing_parts_stay_missing(self):
        out = sm.summarize("생멸치", [product(1, mall="", brand="", price="")], 0, "2026-12-16 10:00:00")
        self.assertIsNone(out["total"])
        self.assertIsNone(out["price"])
        self.assertIsNone(out["top_seller_share"])
        self.assertIsNone(out["top_brand_share"])
        self.assertEqual((out["sellers"], out["branded_ratio"]), (0, 0.0))
        for total in (None, True, -1, "120"):
            self.assertIsNone(sm.summarize("생멸치", [product(1)], total, "2026-12-16 10:00:00")["total"])

    def test_no_products_is_none_not_zero(self):
        for products in ([], None, ["x"], {"rank": 1}):
            self.assertIsNone(sm.summarize("생멸치", products, 100, "2026-12-16 10:00:00"))

    def test_only_numbers_leave(self):
        out = sm.summarize("생멸치", [product(1, title="비밀상품명", mall="비밀가게", brand="비밀브랜드")],
                           10, "2026-12-16 10:00:00")
        text = json.dumps(out, ensure_ascii=False)
        for secret in ("비밀상품명", "비밀가게", "비밀브랜드", "shop.example"):
            self.assertNotIn(secret, text)


class ReadTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.db = str(Path(self.dir.name) / "logic.db")
        conn = sqlite3.connect(self.db)
        conn.executescript("""
            CREATE TABLE collected_serp (id INTEGER PRIMARY KEY AUTOINCREMENT, keyword TEXT NOT NULL,
                collected_date TEXT NOT NULL, total INTEGER DEFAULT 0, products_json TEXT NOT NULL,
                product_count INTEGER DEFAULT 0, source TEXT DEFAULT 'extension', created_at TEXT);
            CREATE TABLE collect_requests (keyword TEXT PRIMARY KEY, status TEXT, requested_at TEXT,
                attempts INTEGER DEFAULT 0);
        """)
        conn.commit()
        conn.close()

    def put(self, keyword, received, products, total=500, cycle=None):
        """received = 실제로 받은 시각('YYYY-MM-DD HH:MM:SS'). cycle = 회차 날짜(밤 21시 이후면 다음 날)."""
        conn = sqlite3.connect(self.db)
        conn.execute("INSERT INTO collected_serp (keyword, collected_date, total, products_json, created_at)"
                     " VALUES (?,?,?,?,?)",
                     (keyword, cycle or received[:10], total, products if isinstance(products, str)
                      else json.dumps(products, ensure_ascii=False), received))
        conn.commit()
        conn.close()

    def read(self, keyword="생멸치"):
        return sm.read_shopping_market(keyword, now=NOW, db_path=self.db)

    def test_latest_received_within_seven_days(self):
        self.put("생멸치", "2026-12-08 10:00:00", [product(1, price="1")])
        self.put("생멸치", "2026-12-11 00:00:00", [product(1, price="2")])   # 7일째 첫 순간 — 쓴다
        self.put("생멸치", "2026-12-15 09:00:00", [product(1, price="3")])
        self.put("다른말", "2026-12-17 09:00:00", [product(1, price="4")])
        out = self.read("  생멸치 ")
        self.assertEqual((out["collected_at"], out["price"]["min"]), ("2026-12-15 09:00:00", 3))

    def test_evening_upload_is_not_a_future_date(self):
        # 밤 21시 이후 업로드는 회차 날짜가 다음 날이다 — 받은 시각으로 고르고 받은 시각을 낸다.
        self.put("생멸치", "2026-12-16 10:00:00", [product(1, price="1")], cycle="2026-12-16")
        self.put("생멸치", "2026-12-17 21:30:00", [product(1, price="2")], cycle="2026-12-18")
        out = sm.read_shopping_market("생멸치", now=datetime(2026, 12, 17, 22, 0, 0), db_path=self.db)
        self.assertEqual((out["collected_at"], out["price"]["min"]), ("2026-12-17 21:30:00", 2))
        self.put("다른말", "2026-12-10 23:59:59", [product(1)], cycle="2026-12-11")   # 회차는 7일 안이나 받은 때는 8일째
        self.assertIsNone(self.read("다른말"))

    def test_received_after_now_is_not_used(self):
        # 조회는 12/17 14:00 — 그보다 뒤에 받았다고 적힌 줄은 쓰지 않는다(시계 어긋남 등).
        self.put("생멸치", "2026-12-17 13:59:59", [product(1, price="1")], cycle="2026-12-17")
        self.put("생멸치", "2026-12-17 23:00:00", [product(1, price="2")], cycle="2026-12-18")
        self.put("생멸치", "2026-12-18 23:00:00", [product(1, price="3")], cycle="2026-12-19")
        out = self.read()
        self.assertEqual((out["collected_at"], out["price"]["min"]), ("2026-12-17 13:59:59", 1))
        self.put("다른말", "2026-12-17 14:00:01", [product(1)])
        self.assertIsNone(self.read("다른말"))
        self.put("경계", "2026-12-17 14:00:00", [product(1)])
        self.assertEqual(self.read("경계")["collected_at"], "2026-12-17 14:00:00")

    def test_old_missing_broken_or_empty_is_none(self):
        self.put("생멸치", "2026-12-10 23:59:59", [product(1)])   # 8일째 — 쓰지 않는다
        self.assertIsNone(self.read())
        self.assertIsNone(self.read("없는말"))
        self.assertIsNone(self.read("   "))
        self.put("깨짐", "2026-12-17 09:00:00", "{not json")
        self.assertIsNone(self.read("깨짐"))
        self.put("빈목록", "2026-12-17 09:00:00", [])
        self.assertIsNone(self.read("빈목록"))

    def test_missing_db_is_not_created(self):
        missing = Path(self.dir.name) / "없는 폴더" / "없는.db"
        missing_here = Path(self.dir.name) / "없는.db"
        for path in (missing, missing_here):
            self.assertIsNone(sm.read_shopping_market("생멸치", now=NOW, db_path=str(path)))
            self.assertFalse(path.exists())

    def test_reads_only(self):
        self.put("생멸치", "2026-12-17 09:00:00", [product(1)])
        before = hashlib.sha256(Path(self.db).read_bytes()).hexdigest()
        self.read()
        self.read("없는말")   # 없을 때도 수집 요청을 넣지 않는다
        self.assertEqual(hashlib.sha256(Path(self.db).read_bytes()).hexdigest(), before)
        conn = sqlite3.connect(self.db)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM collect_requests").fetchone()[0], 0)
        conn.close()

    def test_module_cannot_reach_outside(self):
        tree = ast.parse((BACKEND / "shopping_market.py").read_text(encoding="utf-8"))
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported |= {a.name.split(".")[0] for a in node.names}
            elif isinstance(node, ast.ImportFrom):
                imported.add(node.module.split(".")[0])
        self.assertEqual(imported, {"json", "logging", "re", "sqlite3", "collections", "datetime", "pathlib",
                                    "typing", "database"})


class RouteTests(unittest.TestCase):
    def test_route_needs_login_and_only_reads(self):
        tree = ast.parse((BACKEND / "main.py").read_text(encoding="utf-8"))
        found = [f for f in ast.walk(tree) if isinstance(f, ast.FunctionDef) and any(
            isinstance(d, ast.Call) and getattr(d.func, "attr", "") == "post"
            and d.args and getattr(d.args[0], "value", None) == "/api/keyword/shopping-market"
            for d in f.decorator_list)]
        self.assertEqual(len(found), 1)
        source = ast.unparse(found[0])
        self.assertIn("Depends(get_current_user)", source)
        self.assertIn("read_shopping_market(keyword)", source)
        self.assertNotIn("_shared_crawl", source)
        self.assertNotIn("search_", source)


if __name__ == "__main__":
    unittest.main(verbosity=2)
