"""상세 HTML 에서 더 읽는 값 — 스토어 관심고객수 · 상품명 (2026-12-14 영업팀 요청).

⚠️ **왜 따로 두나** — `naver_crawler.py` 는 requests·bs4 를 불러 배포 회귀 게이트가 import 하지 못한다.
   여기는 표준 라이브러리만 써서 게이트가 직접 시험한다(`keyword_fit`·`detail_html_store` 와 같은 이유).

⚠️ **지어내지 않는다** — 못 읽으면 ``None`` · ``""`` 이다. 0 으로 채우지 않는다(0 은 「재 보니 0」이다).
   숫자는 **전체를 읽을 수 있을 때만** 쓴다 — 「1.2만」을 1 로, 「1,2,3」을 123 으로 읽지 않는다(어림값 · 모르는 표기는 미확인).
   숫자와 단위 사이에 태그 · 주석 · 공백 기호(&nbsp;)가 끼어 있어도 같다 — ``<b>1</b>만`` · ``1&nbsp;만`` 은 1 이 아니다(독립 확인 2차 L5).
   다만 숫자가 든 칸이 끝나고 **다음 항목의 낱말**이 단위 글자로 시작하는 것은 단위가 아니다 —
   ``<dt>관심고객수</dt><dd>123</dd><dt>만족도</dt>`` 는 123 이다(독립 확인 3차 L5 · 정확한 값을 놓치지 않는다).
   라벨과 숫자가 든 글자 태그가 닫힌 **바로 옆 글자 태그**의 단위는 같은 줄이다 — ``<span>관심고객수 1</span><span>만</span>`` 은 1 이 아니다.
   표의 다음 칸이 소수(``<td>123</td><td>4.8점</td>``)면 이어지는 숫자가 아니라 다른 값이다 — 123 이다(독립 확인 4차 L5).

근거(2026-12-14 운영 보관분 300건 실측 · 진단 가지 proposal_probe · 읽기 전용)
  · 관심고객수 — 299건에 ``>관심고객수 12,345</span>`` 모양의 글자로 들어 있다(같은 span 안 · 숫자 앞 공백).
  · 상품명    — 300건 모두 ``<meta property="og:title" content="상품명 : 스토어명">`` 이 있다.
"""
import html as _html
import re

#: 관심고객수로 볼 수 있는 가장 큰 값 — 그보다 크면 다른 숫자를 잘못 읽은 것으로 보고 버린다.
MAX_FANS = 50_000_000

#: 공백으로 치는 것 — 공백 글자와 공백 기호(&nbsp; · &#160; · &#xA0;).
_WS = r"(?:\s|&nbsp;|&#160;|&#[xX][aA]0;)"
#: 숫자 덩어리를 끝까지 잡는다(쉼표 · 점 포함) — 「1.2만」의 1 · 「1,2,3」의 123 처럼 **일부만** 읽지 않으려고.
#: 1번 묶음 = 「관심고객수」와 숫자 사이(공백 · 태그 최대 3개) · 2번 묶음 = 숫자.
_FANS_RX = re.compile(r"관심고객수(" + _WS + r"*(?:<[^>]{0,200}>" + _WS + r"*){0,3})(\d[\d,.]{0,14})")
#: 읽어도 되는 숫자 — 숫자만(12345)이거나 세 자리마다 쉼표(12,345). 그 밖은 모르는 표기다.
_FANS_NUM_RX = re.compile(r"^(?:\d{1,3}(?:,\d{3})+|\d+)$")
#: 숫자 바로 뒤에 붙으면 「어림값」이라는 뜻인 글자(1.2만 · 3천 · 12k · 999+) — 정확한 수가 아니므로 읽지 않는다.
_FANS_APPROX_TAIL = frozenset("만천억조kKmM+~%")
_TAG_RX = re.compile(r"<(/?)([A-Za-z][A-Za-z0-9:-]*)[^<>]{0,400}?(/?)>")
_ENTITY_RX = re.compile(r"&(?:#\d{1,7}|#[xX][0-9a-fA-F]{1,6}|[A-Za-z][A-Za-z0-9]{1,31});")
#: 여닫는 짝이 없는 태그 — 깊이를 바꾸지 않는다.
_VOID_TAGS = frozenset(("img", "input", "meta", "link", "wbr", "source", "area", "base", "col", "embed", "param", "track"))
#: 줄을 가르는 태그 — 그 뒤는 다른 줄이다.
_BREAK_TAGS = frozenset(("br", "hr"))
#: 칸·항목을 가르는 태그 — 이 태그가 열리거나 닫히면 숫자가 든 칸이 끝난 것이다(표 칸 · 목록 항목 · 문단).
#: 그 뒤의 글자는 보통 **다음 항목**이다(``<dd>123</dd><dt>만족도`` 의 「만」은 단위가 아니다 — 독립 확인 3차 L5).
_CELL_TAGS = frozenset(("dt", "dd", "dl", "th", "td", "tr", "table", "thead", "tbody", "tfoot", "li", "ul", "ol", "p", "div",
                        "section", "article", "aside", "header", "footer", "nav", "main", "figure", "figcaption",
                        "h1", "h2", "h3", "h4", "h5", "h6"))
#: 글자를 꾸미기만 하는 태그 — 줄도 칸도 바꾸지 않는다. 라벨과 숫자를 품은 상자를 벗어난 뒤에도 이 태그만 지났으면 같은 줄이다.
_INLINE_TAGS = frozenset(("span", "b", "strong", "em", "i", "u", "s", "small", "sub", "sup", "font", "mark", "ins", "del", "bdi", "bdo",
                          "abbr", "cite", "code", "q", "time", "data", "var", "kbd", "samp"))
#: 단위 글자 뒤에 와도 여전히 단위인 글자 — 「1만명」「3천여」「1만개」「1만이 넘는」「1만원」. 그 밖의 한글·영문이 이어지면 낱말이다(「만족도」「천연」「KC」).
_UNIT_FOLLOW = frozenset("명여개건이가을를은는의에도과와원")
#: 뒤따르는 글의 첫 숫자 덩어리 — 소수(4.8)인지 본다.
_NEXT_NUM_RX = re.compile(r"\d[\d,]*(\.\d+)?")
#: 눈에 안 보이는 글자(폭 없는 공백 · 줄바꿈 금지 표시 · BOM).
_ZERO_WIDTH = frozenset("\u200b\u200c\u200d\u2060\ufeff")
#: 숫자 뒤를 살피는 한도 — 글자 수 · 태그 수.
_TAIL_CHARS, _TAIL_TAGS = 400, 8


def _levels(run):
    """「관심고객수」와 숫자 사이 태그를 지나며 (숫자 자리의 깊이, 지나온 가장 얕은 깊이)를 센다. 라벨 자리가 0 이다.

    가장 얕은 깊이가 라벨과 숫자를 함께 품는 상자다 — ``<span>관심고객수</span><em>7</em>`` 이면 -1."""
    depth = floor = 0
    for m in _TAG_RX.finditer(run):
        name = m.group(2).lower()
        if m.group(1):
            depth -= 1
            floor = min(floor, depth)
        elif not m.group(3) and name not in _VOID_TAGS and name not in _BREAK_TAGS:
            depth += 1
    return depth, floor


def _next_visible(src, pos, depth, floor):
    """숫자 바로 뒤에 처음 보이는 글(12자까지 · 태그 앞에서 끊음)과, 그 사이에 태그를 지났는지 · 칸이 바뀌었는지를 돌려준다.

    돌려주는 것: (보이는 글 · 없으면 "", 태그를 하나라도 지났는가, 칸·항목 태그(_CELL_TAGS)를 지났는가).
    줄을 가르는 태그를 만나면 멈춘다(그 뒤는 다른 줄이다).
    라벨과 숫자를 함께 품은 상자(``floor``)를 벗어난 뒤에는 닫는 태그와 **글자 태그(_INLINE_TAGS)**만 건너 살핀다 —
    ``<span>관심고객수 1</span><span>만</span>`` · ``<a>관심고객수 1</a>만`` 의 「만」은 같은 줄이라 본다.
    상자를 벗어난 뒤 다른 태그(칸 · 단추 · 링크 …)가 **열리면** 그 뒤는 다른 항목이라 멈춘다
    (``…12,345</span><div><button>+ 알림받기`` 의 「+」는 단위가 아니다 — 운영 보관분의 실제 모양)."""
    end = min(len(src), pos + _TAIL_CHARS)
    tags = 0
    tagged = crossed = left = False
    while pos < end:
        ch = src[pos]
        if ch.isspace() or ch in _ZERO_WIDTH:
            pos += 1
            continue
        if ch == "<":
            if src.startswith("<!--", pos):
                j = src.find("-->", pos + 4)
                if j < 0:
                    return "", tagged, crossed
                pos = j + 3
                continue
            m = _TAG_RX.match(src, pos)
            if m:
                name = m.group(2).lower()
                if name in _BREAK_TAGS:
                    return "", tagged, crossed
                if m.group(1):
                    depth -= 1
                    if depth < floor:
                        left = True
                elif not m.group(3) and name not in _VOID_TAGS:
                    depth += 1
                if left and not m.group(1) and name not in _INLINE_TAGS:
                    return "", tagged, crossed     # 상자를 벗어난 뒤 새 칸·부품이 열린다 — 그 뒤는 다른 항목
                tagged = True
                if name in _CELL_TAGS:
                    crossed = True
                tags += 1
                if tags > _TAIL_TAGS:
                    return "", tagged, crossed
                pos = m.end()
                continue
        if ch == "&":
            m = _ENTITY_RX.match(src, pos)
            dec = _html.unescape(m.group(0)) if m else ""
            if m and dec != m.group(0):
                if not dec.strip() or all(c in _ZERO_WIDTH for c in dec):
                    pos = m.end()
                    continue
                return dec[:1] + _html.unescape(src[m.end():m.end() + 24].split("<")[0])[:11], tagged, crossed
        return _html.unescape(src[pos:pos + 24].split("<")[0])[:12], tagged, crossed
    return "", tagged, crossed


def _is_word_start(two):
    """단위 글자로 시작하지만 단위가 아니라 **낱말의 첫 글자**인가 — 「만족도」「천연」「KC인증」.

    단위 글자 바로 뒤에 한글·영문이 이어지면 낱말이다. 「명」「여」「개」「건」과 조사(1만명 · 3천여 · 1만이 넘는)는 단위에 붙는 말이라 뺀다.
    뒤가 비었거나 태그·공백·기호면 단위만 따로 선 것이다(``<div>1</div><div>만</div>``) — 낱말이 아니다."""
    nxt = two[1:2]
    if not nxt or nxt in _UNIT_FOLLOW:
        return False
    return ("가" <= nxt <= "힣") or nxt.isascii() and nxt.isalpha()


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
        src = html or ""
        token = m.group(2).rstrip(".,")       # 문장 끝 마침표 · 쉼표는 숫자가 아니다
        depth, floor = _levels(m.group(1))
        nxt, tagged, crossed = _next_visible(src, m.end(2), depth, floor)
        if nxt[:1] in _FANS_APPROX_TAIL and nxt and not (tagged and _is_word_start(nxt)):
            # 「1.2만」「3천」「999+」「<b>1</b>만」「1&nbsp;만」「<span>…1</span><span>만</span>」 — 어림값은 미확인.
            # 태그를 지난 뒤의 글자는 다른 낱말의 첫 글자일 수 있다(``<dd>123</dd><dt>만족도``) — 낱말이면 단위가 아니다.
            # 태그를 지났어도 단위만 따로 서 있으면(``<div>1</div><div>만</div>``) 어림값으로 본다(모르면 미확인 쪽).
            # 같은 글 안(태그를 안 지남)에서는 낱말처럼 보여도 미확인이다(「1만족」「123 만족도」).
            return None
        if nxt[:1] in ".," and nxt[1:2].isdigit():
            return None                       # 「<b>12</b>,345」「<b>1</b>.2만」 — 숫자가 더 이어진다(전체를 읽지 못했다)
        if nxt[:1].isdigit():
            # 숫자 뒤에 또 숫자가 온다 — 이어지는 숫자일 수 있으면 미확인(「12 345」「<b>12</b><b>345</b>」「<dd>12</dd><dd>345</dd>」).
            # 이어질 수 없는 꼴일 때만 다른 값으로 본다:
            #  · 이미 쉼표로 끊어 쓴 수(12,345) 뒤의 숫자 — 쉼표 없이 이어 붙으면 수가 아니다(``…12,345</span><span>1,234개 상품``).
            #  · 칸이 바뀐 뒤의 소수(``<td>123</td><td>4.8점</td>``) — 관심고객수는 정수라 소수는 다른 지표다.
            nm = _NEXT_NUM_RX.match(nxt)
            if not tagged or not ("," in token or (crossed and nm and nm.group(1))):
                return None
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
