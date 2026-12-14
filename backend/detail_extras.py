"""상세 HTML 에서 더 읽는 값 — 스토어 관심고객수 · 상품명 (2026-12-14 영업팀 요청).

⚠️ **왜 따로 두나** — `naver_crawler.py` 는 requests·bs4 를 불러 배포 회귀 게이트가 import 하지 못한다.
   여기는 표준 라이브러리만 써서 게이트가 직접 시험한다(`keyword_fit`·`detail_html_store` 와 같은 이유).

⚠️ **지어내지 않는다** — 못 읽으면 ``None`` · ``""`` 이다. 0 으로 채우지 않는다(0 은 「재 보니 0」이다).
   숫자는 **전체를 읽을 수 있을 때만** 쓴다 — 「1.2만」을 1 로, 「1,2,3」을 123 으로 읽지 않는다(어림값 · 모르는 표기는 미확인).

근거(2026-12-14 운영 보관분 300건 실측 · 진단 가지 proposal_probe · 읽기 전용)
  · 관심고객수 — 299건에 ``>관심고객수 12,345</span>`` 모양의 글자로 들어 있다(같은 span 안 · 숫자 앞 공백).
  · 상품명    — 300건 모두 ``<meta property="og:title" content="상품명 : 스토어명">`` 이 있다.
"""
import html as _html
import re

#: 관심고객수로 볼 수 있는 가장 큰 값 — 그보다 크면 다른 숫자를 잘못 읽은 것으로 보고 버린다.
MAX_FANS = 50_000_000

#: 숫자 덩어리를 끝까지 잡는다(쉼표 · 점 포함) — 「1.2만」의 1 · 「1,2,3」의 123 처럼 **일부만** 읽지 않으려고.
_FANS_RX = re.compile(r"관심고객수\s*(?:<[^>]{0,200}>\s*){0,3}(\d[\d,.]{0,14})\s*([가-힣A-Za-z+%~]?)")
#: 읽어도 되는 숫자 — 숫자만(12345)이거나 세 자리마다 쉼표(12,345). 그 밖은 모르는 표기다.
_FANS_NUM_RX = re.compile(r"^(?:\d{1,3}(?:,\d{3})+|\d+)$")
#: 숫자 바로 뒤에 붙으면 「어림값」이라는 뜻인 글자(1.2만 · 3천 · 12k · 999+) — 정확한 수가 아니므로 읽지 않는다.
_FANS_APPROX_TAIL = frozenset("만천억조kKmM+~%")
_OG_RX = (
    re.compile(r"<meta[^>]+property=[\"']og:title[\"'][^>]*content=\"([^\"]*)\"", re.I),
    re.compile(r"<meta[^>]+property=[\"']og:title[\"'][^>]*content='([^']*)'", re.I),
    re.compile(r"<meta[^>]+content=\"([^\"]*)\"[^>]*property=[\"']og:title[\"']", re.I),
    re.compile(r"<meta[^>]+content='([^']*)'[^>]*property=[\"']og:title[\"']", re.I),
)


def store_fans(html):
    """스토어 관심고객수(「알림받기」를 누른 고객 수). 못 읽으면 None."""
    try:
        m = _FANS_RX.search(html or "")
        if not m:
            return None
        token, tail = m.group(1).rstrip(".,"), m.group(2)   # 문장 끝 마침표 · 쉼표는 숫자가 아니다
        if tail in _FANS_APPROX_TAIL and tail:
            return None                       # 「1.2만」「3천」「999+」 — 어림값은 미확인
        if not _FANS_NUM_RX.match(token):
            return None                       # 「1.2」「1,2,3」「12,34」 — 숫자 전체를 읽을 수 없으면 미확인
        n = int(token.replace(",", ""))
        return n if 0 <= n <= MAX_FANS else None
    except Exception:
        return None


def product_name(html, store_name=""):
    """상품명 — og:title 「상품명 : 스토어명」의 앞부분. 구분(「 : 」)이 없으면 스토어명만 있는 화면일 수 있어 쓰지 않는다.

    ``store_name`` 을 주면 그것과 같은 글자는 상품명으로 보지 않는다(스토어 홈 HTML 을 붙여 넣은 경우)."""
    try:
        src = html or ""
        raw = ""
        for rx in _OG_RX:
            m = rx.search(src)
            if m:
                raw = m.group(1)
                break
        if not raw:
            return ""
        title = re.sub(r"\s+", " ", _html.unescape(raw)).strip()
        if " : " not in title:
            return ""
        name = title.rsplit(" : ", 1)[0].strip()
        if not (2 <= len(name) <= 200):
            return ""
        if store_name and re.sub(r"\s+", "", name) == re.sub(r"\s+", "", str(store_name)):
            return ""
        return name
    except Exception:
        return ""
