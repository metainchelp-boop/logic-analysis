"""상세 HTML 에서 더 읽는 값 — 스토어 관심고객수 · 상품명 (2026-12-14 영업팀 요청).

⚠️ **왜 따로 두나** — `naver_crawler.py` 는 requests·bs4 를 불러 배포 회귀 게이트가 import 하지 못한다.
   여기는 표준 라이브러리만 써서 게이트가 직접 시험한다(`keyword_fit`·`detail_html_store` 와 같은 이유).

⚠️ **지어내지 않는다** — 못 읽으면 ``None`` · ``""`` 이다. 0 으로 채우지 않는다(0 은 「재 보니 0」이다).

⚠️ **관심고객수는 운영에서 확인한 자리 하나만 읽는다**(독립 확인 5차 L5 — 여러 모양을 읽으려다 다섯 번 틀렸다).
   6차에는 단추 안을 「첫 글」로만 봐서 그림 설명을 단추 글로 읽었다 → 7차부터 단추 안도 운영에서 본 모양 그대로일 때만 받는다.
   글자 모양이 아니라 **태그 구조**로 본다(표준 라이브러리 HTML 파서 — 속성 값 · 스크립트 · 주석 속 글자를 글로 잘못 보지 않는다).
   · 읽는 자리: 스토어 이름 아래, 「도움말」 단추가 바로 뒤에 붙은 글 —

         <div 또는 li> <span>관심고객수 12,345</span> <div> <button> (그림) <span>도움말</span> </button>

     ① ``span`` 안에 글이 그것 하나뿐이다 — 「관심고객수」 · 온전한 정수 하나 · (「명」). 글은 파서가 준 글자로 본다 —
        주석(React 가 끼우는 것 · 낱말 한가운데 든 것 모두)은 걷고 잇고 문자 참조(``&#44;``)는 푼다. 숫자는 0~9 만 읽는다.
        사이에는 공백만 온다(폭 없는 글자 같은 안 보이는 글자가 끼면 읽지 않는다).
     ② 그 ``span`` 은 ``div``·``li`` 가 열린 바로 다음에 온다(그 칸의 첫 글이다 — 앞에 다른 글이 없다).
     ③ ``span`` 이 닫히면 바로 ``div`` · ``button`` 이 열리고, 그 단추 **안이 운영에서 본 모양 그대로**다 —
        그림(``svg`` — 안에는 ``circle`` · ``path`` · ``rect`` 만, 글 없음) 다음에 ``span`` 하나, 그 글이 「도움말」, 그리고 단추가 닫힌다.
        단추 안에 다른 태그나 다른 글이 하나라도 있으면 그 자리가 아니다(그림 설명 ``<desc>도움말</desc>`` 뒤에 「구매하기」가 보이는 단추 — 독립 확인 6차 L5).
        도형 태그는 몇 개든 같고, ``<path/>`` 로 줄여 쓰든 ``<path></path>`` 로 쓰든 같다 — 그림 안에서는 둘이 같은 태그다
        (독립 확인 7차 L5 — 토막 수를 24개로 끊어 세다가 도형 12개짜리 같은 그림을 표기에 따라 다르게 읽었다).
     ④ 조상 태그는 ``html`` · ``body`` · ``div`` · ``ul`` · ``li`` 뿐이다(운영에서 본 것 전부).
     ⑤ 글(라벨 · 단추 글)이 ``hidden`` 속성이 붙은 태그 안에 있으면 안 보이는 글이라 읽지 않는다.
   · 그 밖은 **모두 None** 이다 — 다른 태그에 든 것(``<p>`` · ``<td>`` · ``<dt>/<dd>``), 단추가 없는 것, 숫자가 태그로 나뉜 것,
     어림값(「1.2만」·「999+」), 앞에 글이 붙은 것(``<b>전일</b><span>…``), 지운 글·안 보이는 구역(``<del>`` · ``<template>``) 안의 것,
     뒤에 다른 단추가 오는 것(``…123</span><span>+ 알림받기</span>``), 단추 안이 다른 것(그림이 없다 · 글이 둘이다 · 다른 태그가 있다).
     틀린 값을 싣는 것보다 비우는 것이 낫다(제안서에는 「확인하지 못했습니다」로 나간다).
   · 같은 자리가 여러 번 나오고 값이 서로 다르면 None(어느 것이 스토어 값인지 모른다).
   · 한계 — 화면 꾸밈(``style`` · ``class`` 로 거는 CSS)으로 숨긴 글은 가리지 못한다(CSS 는 읽지 않는다).
     브라우저가 **고쳐 읽는** 표기는 따라 하지 않는다 — 닫는 태그를 빼먹은 것(``<p>`` 를 닫지 않고 ``<div>`` 를 연 것) · 잘못 겹친 태그는
     원문에 적힌 대로 본다. 그래서 브라우저 화면은 같아도 원문 표기가 운영에서 본 것과 다르면 None 일 수 있다(틀린 값은 아니다).
     네이버가 이 자리의 태그를 바꾸면 그때부터 None 이다(틀린 값은 아니다).

근거(운영 보관분 300건 실측 · 진단 가지 proposal_probe=fans · 읽기 전용 · 2026-12-15)
  · 「관심고객」 글자가 있는 299건이 모두 위 자리다(서로 다른 스토어 297곳 · 그 자리 571번). 한 화면에 한 번(조상 html·body·div) 또는
    두 번(둘째는 ul·li 안) 나오고 값은 같다. 글은 ``관심고객수 12,345`` 272건 · ``관심고객수 <!-- -->12,345`` 27건. 다른 자리는 한 건도 없었다.
    뒤의 단추는 571번 모두 ``<div><button><svg><circle></circle><path></path><rect></rect></svg><span>도움말</span></button>`` 이다
    (태그 이름과 글 길이로 본 토막 모양이 571번 모두 같다 · ``hidden`` 속성이 붙은 조상도 없다 — 7차 판으로 다시 대어 확인).
  · 한 건 읽는 데 평균 0.2~0.3초(가장 긴 것 1초).
  · 상품명    — 300건 모두 ``<meta property="og:title" content="상품명 : 스토어명">`` 이 있다.
"""
import html as _html
import re
from html.parser import HTMLParser

#: 관심고객수로 볼 수 있는 가장 큰 값 — 그보다 크면 다른 숫자를 잘못 읽은 것으로 보고 버린다.
MAX_FANS = 50_000_000
#: 이보다 큰 HTML 은 읽지 않는다(올릴 수 있는 상세 HTML 은 10MB 까지다).
MAX_HTML_CHARS = 12_000_000

#: ① 읽는 글 — 「관심고객수」 · 온전한 정수(숫자만이거나 세 자리마다 쉼표 · 0 으로 시작하지 않음) · (「명」). 그 태그의 글 전체가 이 꼴이어야 한다.
_FANS_TEXT_RX = re.compile(r"\s*관심고객수\s*(0|[1-9][0-9]{0,2}(?:,[0-9]{3})+|[1-9][0-9]*)\s*(?:명\s*)?")
#: ① 글을 품는 태그 · ② 그 태그가 첫 글로 들어가는 칸 · ④ 조상으로 올 수 있는 태그 — 운영에서 본 것 전부.
_FANS_HOLDER = "span"
_FANS_PARENTS = frozenset(("div", "li"))
_FANS_ANCESTORS = frozenset(("html", "body", "div", "ul", "li"))
#: ③ 글 다음에 열리는 태그 둘 · 그 단추 안의 모양 — 그림(svg · 그 안은 아래 도형만) → span 하나 → 그 글(공백을 뗀 것).
_FANS_NEXT = ("div", "button")
_FANS_BUTTON_ICON = "svg"
_FANS_BUTTON_SHAPES = frozenset(("circle", "path", "rect"))
_FANS_BUTTON_LABEL = "span"
_FANS_BUTTON_TEXT = "도움말"
#: 닫는 태그가 없는 태그 — 열린 태그 더미에 쌓지 않는다.
_VOID_TAGS = frozenset(("area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"))
#: 안의 글이 화면에 나오지 않는 태그.
_UNSEEN_TAGS = frozenset(("script", "style", "template", "noscript", "textarea", "title", "select", "option", "datalist"))
#: 「/>」로 스스로 닫히는 것은 그림(svg) · 수식(math) 안의 태그뿐이다 — 브라우저가 그렇게 읽는다(``<svg><path/></svg>`` 의 path 는 닫힌 태그다).
#: 그 안에서도 아래 자리부터는 다시 보통 HTML 이라 「/>」를 보지 않는다.
_FOREIGN_ROOTS = frozenset(("svg", "math"))
_FOREIGN_HTML_POINTS = frozenset(("foreignobject", "desc", "title", "annotation-xml"))


class _Tokens(HTMLParser):
    """HTML 을 태그·글 토막으로 나눈다.

    ``toks`` — ("S", 태그, 조상들) · ("E", 태그, None) · ("T", 글, 안 보이는 글인가).
    주석은 버리고, 주석으로 갈린 글은 한 토막으로 잇는다(React 의 ``관심고객수 <!-- -->12,345``). 공백뿐인 글은 싣지 않는다.
    조상은 글을 품는 태그(span)에만 적는다.
    안 보이는 글 — 안의 글이 화면에 나오지 않는 태그(_UNSEEN_TAGS)나 ``hidden`` 속성이 붙은 태그 안의 글.
    """

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.toks = []
        self.stack = []
        self.hide = []                        # stack 과 나란히 — 그 태그 안의 글이 안 보이는가

    def handle_starttag(self, tag, attrs):
        self.toks.append(("S", tag, tuple(self.stack) if tag == _FANS_HOLDER else None))
        if tag not in _VOID_TAGS:
            self.stack.append(tag)
            self.hide.append(tag in _UNSEEN_TAGS or any(name == "hidden" for name, _ in attrs))

    def _foreign(self, tag):
        """이 태그가 그림 · 수식 안의 태그인가(그 태그 자신이 svg · math 인 것 포함)."""
        if tag in _FOREIGN_ROOTS:
            return True
        for t in reversed(self.stack):
            if t in _FOREIGN_HTML_POINTS:
                return False
            if t in _FOREIGN_ROOTS:
                return True
        return False

    def handle_startendtag(self, tag, attrs):
        # 보통 HTML 태그의 「/>」는 브라우저가 보지 않는다 — 빈 태그가 아니면 열린 채다(``<div/>`` 는 ``<div>``).
        # 그림 · 수식 안의 태그는 「/>」로 닫힌다 — ``<path/>`` 와 ``<path></path>`` 가 같은 토막(S · E)이 되게 한다.
        closes = self._foreign(tag) and tag not in _VOID_TAGS
        self.handle_starttag(tag, attrs)
        if closes:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        self.toks.append(("E", tag, None))
        if tag in self.stack:
            at = len(self.stack) - 1 - self.stack[::-1].index(tag)
            del self.stack[at:]
            del self.hide[at:]

    def handle_data(self, data):
        unseen = any(self.hide)
        last = self.toks[-1] if self.toks else None
        if last and last[0] == "T" and last[2] == unseen:
            self.toks[-1] = ("T", last[1] + data, unseen)
        elif data.strip():
            self.toks.append(("T", data, unseen))


def _button_text(toks, k):
    """단추가 열린 다음(``k``)부터 닫힐 때까지가 운영 단추 모양이면 그 글(공백을 뗀 것), 아니면 None.

    모양 — 그림(``svg`` · 안에는 도형 태그만 · 글 없음) → ``span`` 하나(안에는 보이는 글 하나) → 단추 닫힘.
    그 밖의 태그 · 그림 안의 글 · span 밖의 글 · 안 보이는 글 · 둘째 span 이 하나라도 있으면 None 이다(모르면 엄격한 쪽)."""
    end = len(toks)
    if k >= end or toks[k][:2] != ("S", _FANS_BUTTON_ICON):
        return None
    k += 1
    while k < end and toks[k][0] in ("S", "E") and toks[k][1] in _FANS_BUTTON_SHAPES:
        k += 1                                # 그림 안 — 도형 태그가 열리고 닫히는 것만(몇 개든 · 토막 수로 끊지 않는다)
    if k + 4 >= len(toks) or toks[k][:2] != ("E", _FANS_BUTTON_ICON) or toks[k + 1][:2] != ("S", _FANS_BUTTON_LABEL):
        return None
    kind, text, unseen = toks[k + 2]
    if kind != "T" or unseen:
        return None
    if toks[k + 3][:2] != ("E", _FANS_BUTTON_LABEL) or toks[k + 4][:2] != ("E", _FANS_NEXT[1]):
        return None
    return re.sub(r"\s+", "", text)


def _is_fans_spot(toks, i):
    """``toks[i]`` 가 「관심고객수 N」 글일 때 — 운영에서 확인한 그 자리인가(모듈 머리말 ①~④ · ⑤ 는 글을 고를 때 본다)."""
    if i < 2 or i + 3 >= len(toks):
        return False
    parent, holder = toks[i - 2], toks[i - 1]
    if holder[:2] != ("S", _FANS_HOLDER) or parent[0] != "S" or parent[1] not in _FANS_PARENTS:
        return False
    if not all(t in _FANS_ANCESTORS for t in holder[2]):
        return False
    if toks[i + 1][:2] != ("E", _FANS_HOLDER):
        return False
    if toks[i + 2][:2] != ("S", _FANS_NEXT[0]) or toks[i + 3][:2] != ("S", _FANS_NEXT[1]):
        return False
    return _button_text(toks, i + 4) == _FANS_BUTTON_TEXT


def store_fans(html):
    """스토어 관심고객수(「알림받기」를 누른 고객 수). 운영에서 확인한 자리 하나만 읽고, 그 밖은 None(모듈 머리말)."""
    try:
        src = html or ""
        # 원문에 「관심고객수」가 이어져 있는지는 미리 보지 않는다 — 주석이 낱말 한가운데 들어도(``관심고<!-- -->객수``) 화면에는 그대로 보인다
        # (독립 확인 6차 L5). 파서가 준 글로만 본다.
        if not src or len(src) > MAX_HTML_CHARS:
            return None
        p = _Tokens()
        p.feed(src)
        p.close()
        toks = p.toks
        found = set()
        for i, (kind, val, flag) in enumerate(toks):
            if kind != "T" or flag or "관심고객수" not in val:
                continue                      # 글이 아니다 · 안 보이는 글이다 · 그 글이 아니다
            m = _FANS_TEXT_RX.fullmatch(val)
            if not m or not _is_fans_spot(toks, i):
                continue
            n = int(m.group(1).replace(",", ""))
            if 0 <= n <= MAX_FANS:
                found.add(n)
        return found.pop() if len(found) == 1 else None
    except Exception:
        return None


_OG_RX = (
    re.compile(r"<meta[^>]+property=[\"']og:title[\"'][^>]*content=\"([^\"]*)\"", re.I),
    re.compile(r"<meta[^>]+property=[\"']og:title[\"'][^>]*content='([^']*)'", re.I),
    re.compile(r"<meta[^>]+content=\"([^\"]*)\"[^>]*property=[\"']og:title[\"']", re.I),
    re.compile(r"<meta[^>]+content='([^']*)'[^>]*property=[\"']og:title[\"']", re.I),
)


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
