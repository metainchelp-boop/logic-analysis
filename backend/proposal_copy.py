"""맞춤제안서(v3) 문장 — 사실값(proposal_facts)으로 서술형 문장을 만든다 (2026-10-26).

두 겹으로 만든다.
  ① ``template(facts)`` — 규칙으로 쓰는 문장. **항상** 나온다(AI 가 없어도 제안서가 빈칸이 되지 않는다).
  ② ``generate(facts)`` — AI 가 같은 칸을 더 자연스럽게 다시 쓴다. ``validate`` 를 통과한 칸만
     ①을 덮는다. 통과 못 한 칸은 ①이 그대로 남는다.

⚠️ **AI 가 숫자를 지어내면 안 된다** — 검사(validate)는 문장 속 숫자가 사실값에서 나온
   숫자인지 하나하나 대조한다. 하나라도 낯선 숫자가 있으면 그 칸을 버린다.
⚠️ **매출·광고비 금액은 문장에 쓰지 않는다** — 월 매출·월 광고비는 화면에서 사람이 넣는 값이라
   이 단계에서는 모른다. 금액이 필요한 문장은 화면이 계산해 채운다.
⚠️ **「보장」 류 말 금지** — 제안서 하단 안내(「노출수·매출액을 보장하지 않습니다」)와 어긋난다.

⚠️ AI 호출은 ``generate`` 안에서만 일어나고 anthropic 은 그 안에서 import 한다
   — 배포 회귀 게이트는 anthropic 없이 이 파일을 import 한다.
"""

import json
import os
import re
from datetime import date

import keyword_fit

#: 기존 AI 피드백(/api/ai/feedback-all)과 같은 모델을 쓴다(한 곳에서 바꾸면 둘 다 바뀌지는 않으니 함께 볼 것).
MODEL = "claude-sonnet-4-6"

#: 칸 이름과 길이 상한(글자). AI 가 이 밖의 칸을 주면 버린다.
FIELDS = {
    "summary.conclusion": 90, "summary.now": 120, "summary.problem": 120, "summary.solution": 90,
    "diag.situation": 260, "diag.bottleneck": 260, "diag.opportunity": 260,
    "diag.pain1.b": 60, "diag.pain1.t": 140, "diag.pain2.b": 60, "diag.pain2.t": 140,
    "diag.pain3.b": 60, "diag.pain3.t": 140,
    "data.gap1": 70, "data.gap2": 70, "data.gap3": 70,
    "data.improve1": 70, "data.improve2": 70, "data.improve3": 70,
    "funnel.killer": 420,
    "voc.hook1.t": 60, "voc.hook1.use": 70, "voc.hook2.t": 60, "voc.hook2.use": 70,
    "voc.hook3.t": 60, "voc.hook3.use": 70, "voc.killer": 520,
    "h2h.killer": 380,
    "market.b": 90, "market.p": 90, "market.d": 90, "market.killer": 480,
    "timing.b": 120, "timing.killer": 420,
    "persona.killer": 380,
    "targets.killer": 380,
    "expand.killer": 360,
    "oppcost.lead": 220,
}

_BANNED = ("보장", "반드시", "확실히", "100%", "무조건", "1위 달성", "약속드")
#: 광고주가 읽기 어려운 말(2026-12-17 대표 「고치자」) — AI 문장에 있으면 그 칸은 규칙 문장을 쓴다. 규칙 문장에는 이 말이 없다(시험).
_PLAIN_BANNED = ("→", "점령", "영토", "퍼널", "임계점", "분석 키워드")
#: 순위를 못 쟀을 때(rank.status 미확인)의 AI 문장 — **순위·노출·유입을 아예 말하지 않는다**(2026-12-14).
#  ⚠️ 독립 확인 네 번의 기록 — 말뜻을 정규식으로 가리려던 시도는 모두 뚫렸다.
#     1·2차: 「없다/있다는 단정」만 버리고 정직한 문장은 살리려 했다 → 「검색 결과에 나옵니다」 통과 · 「…미노출을 뜻하지 않습니다」 탈락.
#     3차: 「버릴 꼴」 목록에 없는 직접 단정이 통과했다(「검색 순위 1등입니다」) → 기본을 「버림」으로 뒤집고 「앞으로 할 일」 꼴만 남겼다.
#     4차: 그 「앞으로 할 일」 예외가 뚫렸다 — 「방문자가 많아 구매 전환 개선에 집중합니다」는 지금 상태를 전제하고 계획을 덧붙인 문장이다.
#     문장이 계획인지 상태인지를 기계로 가르지 않는다 → **예외를 없앤다.**
#  그래서 이렇게 막는다.
#   ① 규칙 문장이 순위·노출·유입을 말하는 칸(rank_locked)은 AI 문장을 쓰지 않는다 — 검증된 규칙 문장 그대로.
#      (그 주제는 「확인하지 못했다」·「노출을 늘린다」 어느 쪽이든 규칙 문장만 말한다.)
#   ② 나머지 칸의 AI 문장은 순위·노출·유입을 말하는 낱말(_RANK_TALK_RX)이나 상태를 말하는 꼴(②-1~5)이 하나라도 있으면 버린다 —
#      맞는 말이어도, 앞으로 할 일이어도. 그 칸에는 규칙 문장이 들어간다(그 규칙 문장에는 그 주제가 없다).
#  한계 — 주제어 목록 밖의 돌려 말하기(「존재감이 없다」)는 기계로 못 잡는다. 프롬프트 규칙 10 과 「보내기 전 확인」 목록이 받는다.
#  대가 — 순위를 못 잰 제안서에서는 그 주제를 말하는 칸이 AI 로 다듬어지지 않는다(규칙 문장 그대로). 순위를 쟀으면 종전대로 모두 AI 가 다듬는다.
#  글은 keyword_fit.nospace 로 공백을 떼고 소문자로 바꾼 뒤 본다.
_SENT_SPLIT_RX = re.compile(r"[.。!?]+")
#: ②-1 어느 문장에 있든 버리는 말 — 미노출 · 「12위」「1등」 같은 순위 숫자(「1등급」은 품질 등급이라 뺀다)
_RANK_WORD_RX = re.compile(r"미노출|순위권|\d+위(?!권?진입을목표)|\d+등(?!급|분|신)|일등|꼴찌")
#: ②-2 노출·순위·유입을 **주어**로 세운 꼴(상태를 말한다) — 「노출은」「노출이」「순위가」「유입부터」. 「우선순위」·「1순위」는 뺀다.
_RANK_SUBJECT_RX = re.compile(r"노출(?:이|은|도|조차|마저|만이|되|된|됩|됨|돼|중|상태|현황|여부|수준|부족|결손|저조|미흡|양호|충분|안정)"
                              r"|(?<!우선)(?<![\d일이삼사오첫])순위(?:가|는|도|조차|밖|안|내)"
                              r"|유입(?:부터|단계가|단계는|(?:이|은|도|조차)(?![가-힣]{0,4}면))")
#: ②-3 **어디에** 있다/없다 — 「검색 결과에」「1페이지에」「상위에」 뒤에 무슨 말이 오든 버린다(나옵니다 · 표시되지 않습니다 · 올라와 있습니다).
#:      「상세페이지 첫 화면에」·「상세페이지 상단에」는 검색 결과가 아니라 상세페이지 자리다 — 뺀다.
_RANK_PLACE_RX = re.compile(r"(?:검색결과|쇼핑탭|쇼핑검색|1페이지|첫페이지|(?<!페이지)첫화면|상위권|상위|(?<!페이지)상단)(?:에서|에는|에도|에|안에|내에)"
                            r"|검색(?:에서|에는|에도|에)[^.。!?]{0,15}(?:보이|보입|보여|나오|나옵|나와|나타나|나타납|뜨지|뜹니|잡히|잡힙|찾|노출|표시|발견|올라|확인되)"
                            r"|검색(?:하면|해도|했을때|시)[^.。!?]{0,15}(?:보이|보입|보여|나오|나옵|나와|나타나|나타납|뜨지|뜹니|잡히|잡힙|찾|없)")
#: ②-4 노출·순위를 말하는 문장이 **이미 그렇게 됐다**로 끝나는 꼴 — 「노출을 확보했습니다」「노출 확보 상태입니다」
_RANK_TOPIC_RX = re.compile(r"노출|(?<!우선)(?<![\d일이삼사오첫])순위|(?:1페이지|첫페이지|검색결과|쇼핑탭)(?!경쟁|평균|상품|분석)|상위권")
_RANK_DONE_RX = re.compile(r"(?:했|하였|었|았|였|됐|되었|졌)(?:습니다|다|고|으며|지만|는데|으니|으므로)|상태입니다|상태다|중입니다|하고있|되고있|돼있|되어있|해있|와있|라있")
#: ②-5 돌려 말한 「안 보인다/잘 보인다」 — 리뷰를 옮겨 쓰는 칸(voc.hook*)은 구매자 원문이라 보지 않는다
_RANK_SEEN_RX = re.compile(r"눈에(?:잘)?(?:띄|띕|띈)|묻혀|묻히|가려져|보이지않|찾기어렵|찾기힘|찾을수없|찾지못|찾아볼수없|검색되지않|검색이안|발견되지않|발견하기어렵|발견하지못")
#: 순위·노출·유입을 말하는 낱말(주제어) — 하나라도 있으면 그 주제를 말하는 글이다. 예외는 **다른 얘기인 것이 낱말만으로 분명한 것**만 둔다.
#:   순위: 순위 · 랭킹 · 등수 · ○위 · ○등 · 선두 · 최상위 · 상위 · TOP · 베스트 …
#:   노출: 노출 · 검색(아래 예외 말고 모두) · 쇼핑탭 · ○페이지 · 첫 화면 · (결과·목록) 상단 …
#:   유입: 유입 · 트래픽 · 방문 · 조회 · 도달 · 점유 · 클릭
#: 뺀 것 — 「우선순위」 · 「검색량」·「검색 수요」·「검색어」·「검색 키워드」(키워드 지표) · 「검색광고」(광고 상품 이름)
#:      (「월 ○회 검색되는」은 5차까지 뺐다가 주제어로 되돌렸다 — 「매회 검색할 때마다 … 맨 먼저 나옵니다」가 그 틈으로 지나갔다. 뺀 낱말도
#:       같은 문장에 「나온다/보인다」가 있으면 버린다 — _RANK_WHERE_RX · _RANK_APPEAR_RX)
#:      · 「검색 시즌」 · 「상세페이지 첫 화면」·「상세페이지 상단」 · 「1등급」(품질 등급) · 「상위 키워드」.
#: 종전에 뺐던 「1순위」 · 「1페이지 경쟁 상품」 · 「쇼핑 클릭」 · 「유입이 적으면」은 이제 주제어다 — 그 말을 쓰는 규칙 문장 칸은 잠긴다
#: (예외가 많을수록 「검색 1순위 상품입니다」 같은 문장이 그 틈으로 지나간다).
#:      글은 nospace 가 소문자로 바꾼 뒤라 'top10' 은 소문자로 본다('desktop' 은 뺀다).
_RANK_TALK_RX = re.compile(r"노출|(?<!우선)순위|랭킹|랭크|등수|\d+위|\d+등(?!급|분|신)|일등|꼴찌|선두|최상위|최상단|최하위|하위권|맨위"
                           r"|(?<![a-z])top\d*|톱\d|탑\d|베스트|(?<![a-z])best|넘버원|인기순|판매순"
                           r"|유입|트래픽|방문|조회|도달|점유|클릭"
                           r"|\d+페이지|첫페이지|쇼핑탭|(?<!페이지)첫화면"
                           r"|상위(?!키워드|검색어)|(?:결과|목록)상단|상단(?:에|으로)(?:올라|올리|뜨|떠|보이|위치|자리|진입|랭)"
                           r"|검색(?!량|수요|어|광고|시즌|시장|의도|키워드)")
#: 자리를 말하는 낱말 — 「맨 먼저」「맨 앞」「가장 위」「첫 번째로」. 검색 결과의 자리를 주제어 없이 말할 때 쓰는 말이다
#: (「매회 검색할 때마다 이 상품이 맨 먼저 나옵니다」 — 독립 확인 5차 L2). 「가장 먼저 할 일」 같은 글도 함께 버려진다(대가 · 규칙 문장이 대신 들어간다).
_RANK_POS_RX = re.compile(r"맨(?:먼저|앞|처음|위|꼭대기|윗)|(?:가장|제일)(?:먼저|앞|위|처음|윗)|첫(?:번째|째|줄|자리|머리)|1번째|한번째"
                          r"|앞(?:자리|순서|줄|쪽에)|윗(?:자리|줄|쪽에)|먼저(?:나오|나옵|나와|나온|보이|보입|보여|뜨|뜹|떠|뜬|잡히|잡힙)")
#: 「어디서 찾는다」는 말 — 검색(예외로 둔 '검색량'·'검색어' 포함) · 네이버 · 쇼핑. 같은 문장에 「나온다/보인다/뜬다」(_RANK_APPEAR_RX)가 있으면
#: 검색 결과에 어떻게 나오는지를 말하는 글이다 — 「검색어를 넣으면 이 상품이 바로 나옵니다」 · 「네이버에서 이 상품이 잘 보입니다」.
_RANK_WHERE_RX = re.compile(r"검색|네이버|쇼핑|포털|가격비교")
_RANK_APPEAR_RX = re.compile(r"나오|나옵|나와|나온|나올|나타나|나타납|나타난|뜨는|뜨지|뜨고|뜨면|뜹|뜬다|뜰|떠오|떠있|떴|보이|보입|보여|보인|보일"
                             r"|잡히|잡힙|잡혀|걸리|걸립|걸려|올라오|올라옵|올라와|올라있|찾아지|찾을수|찾기|찾지|발견|자리잡|자리를잡|위치")
#: 경쟁 속 처지를 말하는 낱말 — 「밀려 있다」「앞서 있다」「열세다」「존재감이 약하다」「2쪽에 머문다」. 「어디서」와 같은 문장에 있으면
#: 검색 결과 속 자리를 돌려 말한 글이다(「네이버에서 이 상품은 경쟁사보다 앞서 있습니다」 · 「검색어 기준으로 뒤쪽에 있습니다」).
_RANK_RIVAL_RX = re.compile(r"밀려|밀리|밀립|앞서|앞선|앞섭|뒤처|뒤쳐|뒤지|뒤진|우세|열세|강세|약세|우위|존재감|입지|두각|돋보"
                            r"|(?:뒤|아래)쪽|\d쪽|머물|머무|선택받|지나치|지나칩|만나기|만날수|눈에들|줄줄이")
#: ① 규칙 문장이 순위 미확인을 다루는 꼴 — 「순위는 이번 분석에서 확인하지 못했습니다」「순위를 확인한 뒤」「순위는 상담 때 함께 확인해」
_RANK_UNKNOWN_RULE_RX = re.compile(r"순위[^.。!?]{0,24}(?:확인하지못|확인한뒤|함께확인)")
#: 「모른다」고 쓴 말 — 상품명 단정 검사 전에 걷어 낸다
_UNKNOWN_RX = re.compile(r"확인하지못|확인못|확인할수없|확인할자료[가는도]?없|재지못|측정하지못|읽지못|알수없|파악하지못|미확인")
#: 상품명을 모를 때 나오면 안 되는 단정 — 모르는 상품명에 「○○가 없다」고 쓰지 않는다.
#: 문장을 나누지 않는다 — 「상품명」 뒤 어디든 그 말이 오면 버린다(공백을 뗀 글에서는 마침표가 문장 끝인지 알 수 없다 · 독립 확인 6차 L2 와 같은 틈).
_NAME_CLAIM_RX = re.compile(r"상품명.*(없습니다|없어|없는|빠져|누락|포함되어있지|들어있지않)", re.S)


#: 순위를 못 잰 제안서의 AI 문장을 어떻게 할지 — 서버 .env 의 ``PROPOSAL_RANK_UNKNOWN_COPY``.
#:   (없음 · 기본) — AI 를 부르지 않고 **규칙 문장만** 쓴다. 순위 얘기가 샐 길이 없다(대가 — 그 제안서에는 AI 가 다듬은 문장이 없다).
#:   filter(· ai · on) — AI 문장을 쓰되 ①②로 거른다. 목록 밖의 돌려 말하기는 막지 못한다(한계 — 독립 확인 여섯 번 모두 새 문장이 지나갔다).
#: 기본을 규칙 문장으로 둔 까닭(7차 · 2026-12-15) — 「못 잰 순위를 고객에게 단정하지 않는다」를 확인할 수 있는 쪽이 이쪽뿐이다.
#: 값이 없거나 모르는 값이면 규칙 문장이다(모르면 안전한 쪽). 순위를 잰 제안서는 이 값과 상관없이 AI 가 다듬는다.
#: ⚠️ 값은 프로세스가 뜰 때의 환경에서 읽는다 — 서버 .env 를 고친 것만으로는 바뀌지 않고 **컨테이너를 다시 띄워야** 한다(compose env_file).
RANK_UNKNOWN_COPY_ENV = "PROPOSAL_RANK_UNKNOWN_COPY"
_RANK_UNKNOWN_FILTER_VALUES = ("filter", "ai", "on")


def rank_unknown_rules_only():
    """순위를 못 잰 제안서는 규칙 문장만 쓰는가 — 기본이 그렇다. ``PROPOSAL_RANK_UNKNOWN_COPY=filter``(· ai · on)일 때만 AI 문장을 걸러 쓴다."""
    return os.getenv(RANK_UNKNOWN_COPY_ENV, "").strip().lower() not in _RANK_UNKNOWN_FILTER_VALUES


def is_rank_unknown(f):
    """판본 3 사실값에서 순위를 못 쟀는가(옛 사실값은 이 구분이 없어 False)."""
    return (f.get("version") or 0) >= 3 and _get(f, "rank.status") == "미확인"


def rank_state_said(text_ns, quote=False):
    """순위를 못 쟀는데 순위·노출·유입을 말했는가 — ``text_ns`` 는 공백을 뗀 글. 상태든 계획이든 그 주제를 꺼내면 True 다.

    ``quote`` 는 리뷰를 옮겨 쓰는 칸(voc.hook*) — 구매자 원문의 「눈에 띄는」「찾지 못했다」는 검색 노출 얘기가 아니라 보지 않는다.
    """
    if _RANK_TALK_RX.search(text_ns) or _RANK_POS_RX.search(text_ns):
        return True
    if _RANK_WORD_RX.search(text_ns) or _RANK_SUBJECT_RX.search(text_ns) or _RANK_PLACE_RX.search(text_ns):
        return True
    if not quote and _RANK_SEEN_RX.search(text_ns):
        return True
    # 「검색어를 넣으면 … 나옵니다」 · 「네이버에서 … 앞서 있습니다」 — 어디서 + 나온다/보인다/밀린다.
    # **칸 전체**에서 본다(문장을 나누지 않는다) — 글은 공백을 뗀 뒤라 마침표가 문장 끝인지 주소·소수점인지 알 수 없다
    # (「네이버 쇼핑(example.test)에서 이 상품이 잘 보입니다」가 주소의 점에서 갈려 지나갔다 — 독립 확인 6차 L2).
    if _RANK_WHERE_RX.search(text_ns) and (_RANK_APPEAR_RX.search(text_ns) or _RANK_RIVAL_RX.search(text_ns)):
        return True
    for sent in _SENT_SPLIT_RX.split(text_ns):
        m = _RANK_TOPIC_RX.search(sent)
        if m and _RANK_DONE_RX.search(sent[m.start():]):
            return True
    return False


def rank_locked(base):
    """규칙 문장이 순위·노출·유입을 말하는 칸 — 순위를 못 쟀을 때 이 칸은 AI 문장을 쓰지 않는다.

    「순위를 확인하지 못했다」고 적은 칸뿐 아니라 「노출을 늘린다」처럼 그 주제를 꺼낸 칸이 모두 든다.
    그래서 잠기지 않은 칸의 규칙 문장은 스스로 검사(rank_state_said)를 통과한다 — 잠긴 칸은 규칙 문장이, 열린 칸은 그 주제 없는 글이 채운다."""
    out = set()
    for k, v in (base or {}).items():
        if not isinstance(v, str):
            continue
        vn = keyword_fit.nospace(v)
        if _RANK_UNKNOWN_RULE_RX.search(vn) or rank_state_said(vn, quote=k.startswith("voc.hook")):
            out.add(k)
    return out


def name_claimed(text_ns):
    """상품명을 모르는데 상품명에 무엇이 「없다」고 단정했는가 — ``text_ns`` 는 공백을 뗀 글."""
    return bool(_NAME_CLAIM_RX.search(_UNKNOWN_RX.sub("", text_ns)))


# ───────────────────────── 조사 ─────────────────────────

_JOSA = {"은": ("은", "는"), "는": ("은", "는"), "이": ("이", "가"), "가": ("이", "가"),
         "을": ("을", "를"), "를": ("을", "를"), "과": ("과", "와"), "와": ("과", "와")}


def j(word, josa):
    """받침에 맞는 조사를 붙인다. 한글로 끝나지 않으면(영문·숫자·따옴표) 받침 있는 쪽을 쓴다."""
    w = str(word or "")
    a, b = _JOSA[josa]
    last = w.rstrip("'\"」)")[-1:] if w else ""
    if last and "가" <= last <= "힣":
        return w + (a if (ord(last) - 0xAC00) % 28 else b)
    return w + a


# ───────────────────────── 숫자 표기 ─────────────────────────

def n(v):
    try:
        return f"{int(v):,}"
    except Exception:
        return "-"


def _q(s):
    return f"'{s}'"


def _get(d, path, default=None):
    cur = d
    for p in path.split("."):
        if not isinstance(cur, dict):
            return default
        cur = cur.get(p)
    return default if cur is None else cur


# ───────────────────────── ① 규칙 문장 ─────────────────────────

def template(f):
    store = _get(f, "store.name", "고객사")
    prod = _get(f, "product", {}) or {}
    main = _get(f, "main", {}) or {}
    kw = main.get("keyword") or "대표 키워드"
    rv = f.get("review") or {}
    dt = f.get("detail") or {}
    seo = f.get("seo") or {}
    rank = f.get("rank") or {}
    fl = f.get("flags") or {}
    kws = f.get("keywords") or {}
    targets = kws.get("targets") or []
    t1 = targets[0] if targets else None
    t2 = targets[1] if len(targets) > 1 else None
    dl = f.get("datalab") or {}
    # ⚠️ 카테고리 인기어·급상승어는 이 상품에 맞는(fit) 것만 문장에 쓴다(2026-11-13 사고: '빼빼로데이'를 상품명에 넣으라고 썼다).
    #    fit 이 없는 옛 사실값(판본 1)은 종전처럼 전부 쓴다.
    pop_all = dl.get("categoryPopular") or []
    pop = _fit_only(pop_all)
    rising = _fit_only(dl.get("rising") or [])

    def tk(t):
        if not t:
            return ""
        return f"{_q(t['keyword'])}(월 {n(t['total'])}회)" if t.get("total") else f"{_q(t['keyword'])}(검색량 미확인)"

    tpair = " · ".join(x for x in (tk(t1), tk(t2)) if x)
    # 상품명에 이미 들어 있는 키워드를 「없다」고 쓰지 않는다 — 빠진 것만 말한다.
    missing = set(kws.get("targetsMissingInName") or [])
    miss = [t for t in targets if t["keyword"] in missing][:2]
    mpair = " · ".join(tk(t) for t in miss)
    mnames = "·".join(_q(t["keyword"]) for t in miss)
    tnames = "·".join(_q(t["keyword"]) for t in targets[:2]) or "검색량이 큰 키워드"
    rank_txt = (f"{rank.get('rank')}위" if rank.get("status") == "노출"
                else ("상위권 노출이 확인되지 않은" if rank.get("status") == "미노출" else "순위를 확인하지 못한"))
    # 순위를 쟀는가 — 못 쟀으면(경쟁 상품 자료 없음 · 판본 3) 「노출이 안 된다」고 단정하지 않는다(2026-12-14).
    # 옛 사실값(판본 1·2)은 exposureGap 이 늘 참·거짓이라 종전 문장 그대로다.
    gap = fl.get("exposureGap")
    rank_unknown = gap is None
    trust_txt = (f"리뷰 {n(rv.get('count'))}건·평점 {rv.get('rating')}점" if rv.get("count") else "리뷰 정보 미확인")
    detail_txt = (f"상세페이지 진단 {dt.get('score')}점({dt.get('grade')})" if dt.get("score") is not None else "")
    c = {}

    # 3줄 요약
    if rank_unknown:
        c["summary.conclusion"] = (f"{store}의 성장은 노출·전환·재구매를 함께 끌어올릴 때 가장 빠릅니다 — "
                                   "쇼핑 검색 순위는 상담 때 함께 확인해 우선순위를 정합니다")
        c["summary.now"] = (f"{trust_txt}의 신뢰를 갖췄습니다. {_q(kw)} 검색에서의 순위는 이번 분석에서 확인하지 못했습니다."
                            if rv.get("count") else
                            f"{_q(kw)} 검색에서의 순위와 리뷰 정보는 이번 분석에서 확인하지 못했습니다.")
    elif gap:
        c["summary.conclusion"] = f"{store}의 성장 병목은 노출 결손입니다 — 상품명·상세페이지·광고를 함께 고치면 90일 안에 반등할 수 있습니다"
        c["summary.now"] = f"{trust_txt}의 신뢰를 갖췄지만, {_q(kw)} 검색에서 {rank_txt} 상태입니다."
    else:
        c["summary.conclusion"] = f"{j(store, '은')} 이미 노출을 확보했습니다 — 전환과 재구매를 끌어올리면 매출 성장 속도를 높일 수 있습니다"
        c["summary.now"] = f"{_q(kw)} 검색 {rank_txt}에 {j(trust_txt, '을')} 확보한 상태입니다."
    c["summary.problem"] = (f"고객이 실제로 찾는 {j(mpair, '가')} 상품명 앞에 없어 검색 수요를 놓치고 있습니다."
                            if mpair else
                            f"{_q(kw)} 수요를 매출로 바꾸는 전환·재구매 장치가 더 필요합니다.")
    c["summary.solution"] = "12개 품목을 노출·전환·재구매 3축으로 통합 운영해 매출을 끌어올립니다."

    # 진단 서술
    price_txt = f"{n(prod.get('price'))}원에 판매하고 있으며, " if prod.get("price") else ""
    pname = (prod.get("categoryLeaf") + " 상품") if prod.get("categoryLeaf") else "상품"
    strength = ", ".join(f"'{s['keyword']}'" for s in (rv.get("strengths") or [])[:2])
    sit = f"{j(store, '은')} {j(pname, '을')} {price_txt}{trust_txt}의 신뢰 기반"
    sit += f"과 {detail_txt}의 완성도를 갖추고 있습니다." if detail_txt else "을 갖추고 있습니다."
    if strength:
        sit += f" 구매자는 {strength} 같은 말을 가장 많이 남기고 있어 상품 만족도는 높은 편입니다."
    c["diag.situation"] = sit
    bt = []
    if fl.get("nameMissesTargets") and t1:
        bt.append("그러나 상품명과 판매 키워드가 고객의 검색어와 어긋나 있습니다.")
    if main.get("total") is not None:
        bt.append(f"이번에 살펴본 키워드 {j(_q(kw), '는')} 월 {n(main.get('total'))}회 검색되고,")
    if rank_unknown:
        bt.append("이 키워드에서의 쇼핑 검색 순위는 이번 분석에서 확인하지 못했습니다.")
    else:
        bt.append(f"현재 이 키워드에서 {rank_txt} 상태입니다." if rank.get("status") != "노출" else f"현재 {rank_txt}에 노출되고 있습니다.")
    if seo.get("score") is not None:
        # 상품명·순위를 못 받은 채 계산된 점수에는 등급(「개선 필요」)을 달지 않는다 — 못 받은 칸이 0점으로 들어가 낮게 나온다(2026-12-14).
        bt.append(f"SEO 진단은 {seo['score']}점입니다." if seo.get("partial") else f"SEO 진단은 {seo['score']}점({seo['label']})입니다.")
    c["diag.bottleneck"] = " ".join(bt)
    if t1:
        op = f"같은 상품으로 {j(tpair, '를')} 공략할 수 있습니다."
        r0 = rising[0] if rising else None
        if r0 and r0.get("growth"):
            op += f" 특히 {j(_q(r0['keyword']), '는')} 최근 {r0['growth']}% 늘어난 급상승 키워드입니다."
        comps = {t["comp"] for t in targets[:2] if t.get("comp")}
        if comps:
            op += f" 경쟁강도가 '{'·'.join(sorted(comps))}'이므로, 상품명 정비와 쇼핑검색광고를 함께 진행하면 빠르게 노출을 늘릴 수 있습니다."
    else:
        op = "연관 키워드에서 검색량이 있는 구매형 말을 골라 상품명과 광고에 반영하면 노출 면적을 넓힐 수 있습니다."
    c["diag.opportunity"] = op

    pains = []
    if rank_unknown:
        pains.append(("신규 주문이 기대만큼 늘지 않는다고 느끼실 수 있습니다.",
                      "고객이 검색하는 말과 상품명·광고 키워드가 어긋나면 처음 보는 고객이 상품을 만날 기회가 줄어듭니다."))
    elif gap:
        pains.append(("리뷰와 평점은 좋은데 신규 주문이 기대만큼 늘지 않으실 것입니다." if fl.get("trustOk") else
                      "신규 주문이 기대만큼 늘지 않으실 것입니다.",
                      "고객이 검색하는 말로 상품이 보이지 않아 처음 보는 고객이 상품을 만날 기회 자체가 적기 때문입니다."))
    else:
        pains.append(("노출은 되는데 매출로 이어지는 비율이 아쉬우실 것입니다.",
                      "들어온 고객을 결제까지 이끄는 상세페이지·후기·혜택 장치가 부족하면 노출이 매출로 바뀌지 않습니다."))
    pains.append(("광고를 해 봐도 쓴 돈만큼 효과가 있는지 확신하기 어려우셨을 것입니다.",
                  "검색량이 작은 말에 집중하면 클릭이 적고, 큰 키워드는 경쟁이 높아 비용 부담이 큽니다."
                  if (main.get("total") or 0) < 1000 else
                  "전환 추적 없이 광고를 운영하면 어떤 키워드가 매출로 이어졌는지 알 수 없습니다."))
    pains.append(("매출이 단골 재주문에 기대고 있어 성장이 정체된 느낌이 드실 것입니다.",
                  "신규 유입이 적으면 재구매 고객만으로는 매출이 오르기 어렵고, 수요가 몰리는 시기에 준비가 안 되어 있으면 그 기회도 경쟁사에 넘어갑니다."))
    for i, (b, t) in enumerate(pains[:3], 1):
        c[f"diag.pain{i}.b"], c[f"diag.pain{i}.t"] = b, t

    gaps, imp = [], []
    if mnames:
        gaps.append(f"상품명 앞부분에 검색량 큰 {j(mnames, '가')} 없습니다")
        imp.append(f"{j(mnames, '를')} 상품명 앞 30자 안에 배치")
    if dt.get("missing"):
        gaps.append(f"상세페이지에 {j('·'.join(dt['missing'][:2]), '이')} 없습니다")
    if main.get("comp") == "높음" or (main.get("adDepth") or 0) >= 5:
        ad = f"(평균 광고 {main.get('adDepth')}개)" if main.get("adDepth") else ""
        gaps.append(f"파워링크 경쟁이 높습니다{ad}")
    if (rv.get("count") or 0) < 100:
        imp.append("사진 리뷰를 30개 이상 모아 손님이 믿고 사게 만들기")
    peak = dl.get("peakMonthNames") or []
    if peak:
        imp.append(f"수요가 가장 높았던 {peak[0]} 같은 시기 전에 광고·SEO 선점")
    while len(gaps) < 3:
        gaps.append(["전환 추적(픽셀) 장치가 없어 광고 성과 확인이 어렵습니다",
                     "재구매를 이끄는 메시지·이벤트 운영이 부족합니다",
                     "후기 콘텐츠(블로그·인스타)가 검색에 충분히 쌓이지 않았습니다"][len(gaps) % 3])
    while len(imp) < 3:
        imp.append(["쇼핑검색광고로 초기 노출과 판매 데이터 확보",
                    "리뷰·알림받기·쿠폰 이벤트로 재구매 유도",
                    "전환 추적 스크립트 설치로 광고 효율 측정"][len(imp) % 3])
    for i in range(3):
        c[f"data.gap{i+1}"], c[f"data.improve{i+1}"] = gaps[i], imp[i]

    # 퍼널
    weakest = fl.get("weakest")
    fk = f"{store}에서 손님이 사기까지 거치는 단계 가운데 가장 많이 빠져나가는 곳은 「{weakest}」 단계입니다. "
    if not weakest:
        # 순위를 못 쟀고 확인된 단계에는 약점이 없다 — 「어디가 가장 약하다」고 말하지 않는다.
        known = " · ".join(x for x in (trust_txt if rv.get("count") else "", detail_txt) if x)
        fk = ("이번 분석에서는 쇼핑 검색 순위를 확인하지 못해 유입 단계를 판단하지 않았습니다. "
              + (f"확인된 것은 {known}입니다. " if known else "")
              + "순위를 확인한 뒤 가장 약한 단계부터 열고, 쌓이는 데이터로 구간별 우선순위를 다시 정합니다.")
    elif rank_unknown:
        fk = (f"확인된 단계 가운데 가장 먼저 보완할 곳은 「{weakest}」 단계입니다. "
              + ("후기·평점이 구매 결정을 받쳐 주도록 체험단과 리뷰 이벤트로 신뢰 자산을 먼저 쌓습니다. " if weakest == "신뢰" else
                 "상세페이지 구성과 첫 화면 문구를 구매 결정 순서에 맞춰 다시 짭니다. ")
              + "쇼핑 검색 순위는 이번 분석에서 확인하지 못해, 유입 단계는 순위를 확인한 뒤 판단합니다.")
    elif weakest == "유입":
        fk += (f"{trust_txt}{(' · ' + detail_txt) if detail_txt else ''}은 들어온 고객을 구매로 바꿀 힘이 있다는 뜻이지만, "
               "고객이 검색하는 말로 상품이 보이지 않으면 그 힘을 쓸 기회가 없습니다. "
               "따라서 상품명 정비와 쇼핑검색광고로 유입을 먼저 열고, 그다음 상세페이지·포토리뷰로 전환을 한 단계 더 끌어올리는 순서가 맞습니다.")
    elif weakest == "신뢰":
        fk += "노출은 확보됐지만 후기·평점이 구매 결정을 받쳐 주지 못합니다. 체험단과 리뷰 이벤트로 신뢰 자산을 먼저 쌓아야 유입이 매출로 바뀝니다."
    elif weakest == "구매":
        fk += "들어온 고객이 상세페이지에서 결제로 넘어가지 못합니다. 상세페이지 구성과 첫 화면 문구를 구매 결정 순서에 맞춰 다시 짜는 것이 우선입니다."
    else:
        fk += "노출·신뢰·구매는 갖춰져 있으므로, 이벤트·메시지로 재구매를 끌어올리면 같은 고객에게서 매출이 더 나옵니다."
    c["funnel.killer"] = fk

    # 고객의 말
    sents = rv.get("sentences") or []
    strengths = [s["keyword"] for s in (rv.get("strengths") or [])]
    hooks = []
    for s in sents[:3]:
        hooks.append((f"\"{s[:28]}\"", "실제 리뷰 문장 · 썸네일·광고 소재 · 상세페이지 첫 화면"))
    while len(hooks) < 3:
        sw = strengths[len(hooks)] if len(strengths) > len(hooks) else None
        hooks.append((f"구매자가 먼저 말한 '{sw}' — 직접 확인해 보세요" if sw else "구매 후기로 확인하는 만족",
                      "강점 키워드 · 체험단 제목·광고 소재"))
    for i, (t, u) in enumerate(hooks[:3], 1):
        c[f"voc.hook{i}.t"], c[f"voc.hook{i}.use"] = t, u
    vk = ""
    if strengths:
        vk = f"구매자 리뷰에서 가장 많이 나온 말은 {', '.join(_q(s) for s in strengths[:4])}입니다. "
    vk += "위 문구는 모두 실제 리뷰 표현을 바탕으로 만들어 과장 없이 쓸 수 있습니다. "
    if rv.get("complaint"):
        # 「반복된 보완 요청」은 읽는 사람이 뜻을 몰랐다(2026-12-14 영업팀) — 장표 칸 이름(「아쉬운 점」)과 같은 말로 쓴다.
        vk += f"반대로 후기에 적힌 아쉬운 점(「{rv['complaint'][:40]}」)은 상세페이지에 미리 안내해 두면 구매 망설임을 줄일 수 있습니다. "
    vk += "이 강점 키워드를 체험단 가이드에도 필수로 넣어, 새로 쌓이는 후기가 같은 메시지를 반복하도록 설계합니다."
    c["voc.killer"] = vk

    # 정면 비교
    comp = f.get("competitors")
    if comp:
        c["h2h.killer"] = (f"1페이지 상품 {comp['count']}개의 평균 판매가는 {n(comp['avgPrice'])}원입니다. "
                           "가격만으로 싸우기보다 상품명 SEO와 리뷰로 자연 노출을 함께 확보해야 같은 예산으로 우위를 만들 수 있습니다.")
    else:
        hk = "이번 분석에서는 1페이지 경쟁 상품 값이 수집되지 않아 격차를 숫자로 계산하지 않았습니다. "
        if main.get("comp") == "높음":
            hk += f"다만 {j(_q(kw), '는')} 광고 경쟁이 '높음'인 키워드로 확인되었습니다. 경쟁사도 광고로 자리를 지키고 있다는 뜻이므로, 광고만으로 싸우기보다 상품명 SEO와 리뷰로 자연 노출을 함께 확보해야 같은 예산으로 우위를 만들 수 있습니다."
        else:
            hk += "경쟁 상품 정보를 받아 정밀 비교한 뒤 격차부터 좁힙니다."
        c["h2h.killer"] = hk

    # 시장 지형
    leaf = prod.get("categoryLeaf") or "이"
    c["market.b"] = f"{leaf} 카테고리에서 고객이 가장 많이 찾는 키워드를 데이터랩으로 분석했습니다."
    c["market.p"] = "고객은 상품의 세부 이름보다 넓은 말과 용량·용도 같은 말로 먼저 검색합니다."
    c["market.d"] = "그 가운데 이 상품을 찾는 말만 골라 상품명과 광고에 넣어, 찾는 손님을 데려옵니다."
    if pop:
        names = "·".join(_q(p["keyword"]) for p in pop[:2])
        mk = f"{leaf} 카테고리 인기 검색어 가운데 이 상품과 맞닿은 말은 {names}입니다. "
        r0 = rising[0] if rising else None
        if r0 and r0.get("growth"):
            mk += f"{j(_q(r0['keyword']), '는')} 최근 {r0['growth']}% 늘어 급상승 키워드에도 올랐습니다. "
        mk += ("카테고리 인기 검색어는 시장 전체의 흐름이라 상품명에 그대로 넣지 않습니다. 상품명에는 우리 상품을 정확히 가리키는 말만 쓰고, "
               "이 말들은 광고 키워드와 상세페이지 문구를 정할 때 참고합니다. ")
        info = [p for p in pop if any(m in p["keyword"] for m in ("추천", "후기", "비교"))]
        if info:
            mk += f"반면 {_q(info[0]['keyword'])}처럼 정보를 찾는 말은 구매까지 거리가 멀어, 광고보다는 체험단·블로그 후기로 접근하는 편이 효율적입니다."
        c["market.killer"] = mk
    elif pop_all:
        c["market.killer"] = (f"{leaf} 카테고리 인기 검색어에는 시즌 행사나 다른 상품을 찾는 말이 섞여 있어, 이 상품에 그대로 쓸 말은 없었습니다. "
                              "그래서 공략 키워드는 연관 키워드 가운데 이 상품을 찾는 말만 골라 따로 정했습니다.")
    else:
        c["market.killer"] = "이번 분석에서는 카테고리 인기 키워드가 수집되지 않았습니다. 연관 키워드의 검색량을 기준으로 공략 순서를 정합니다."

    # 타이밍
    months = dl.get("months") or []
    if months:
        pk = dl.get("peakMonthNames") or []
        what = "쇼핑 클릭" if dl.get("monthsSource") == "shopping" and "monthsSource" in dl else "검색"
        c["timing.b"] = (f"{_q(kw)} {what}은 평소 평균 {dl.get('avgIndex')} 수준이다가 {', '.join(pk[:2])}에 가장 높았습니다(최고 100 기준)."
                         if pk else f"{_q(kw)} 월별 {what} 지수를 분석했습니다.")
    else:
        c["timing.b"] = f"{_q(kw)} 월별 검색 추이가 이번 분석에서 수집되지 않았습니다."
    c["timing.killer"] = ("마케팅은 수요가 몰릴 때에만 하는 것이 아닙니다. 평소에는 리뷰·SEO·콘텐츠 자산을 쌓아 매출 하락을 방어하고, "
                          "수요가 오르는 때에는 그 자산으로 최저 비용에 1페이지를 선점합니다. 수요가 몰릴 때 뒤늦게 광고를 켜면 모든 경쟁사가 "
                          "입찰에 뛰어들어 클릭 단가가 최고조가 됩니다 — 끊김 없는 연중 운영이 평소의 손실을 줄이고 수요 상승기의 이익을 키웁니다.")

    # 페르소나
    dev = f.get("device") or {}
    pk_day = dl.get("peakDay")
    pt = ""
    if dev:
        pt += f"검색은 모바일 {dev['mobile']}%·PC {dev['pc']}%로 일어나므로, "
        pt += ("모바일 화면에서 상품명과 썸네일이 잘 보이도록 최적화해야 합니다. " if dev["mobile"] >= 60
               else "두 기기 모두에서 상품명과 썸네일이 잘 보이도록 최적화해야 합니다. ")
    if pk_day:
        pt += f"요일로는 {pk_day}요일에 검색이 가장 많습니다. 광고 예산과 체험단 후기 게시, 재구매 메시지 발송을 그 요일 전후에 집중하면 같은 비용으로 더 높은 효율을 낼 수 있습니다."
    c["persona.killer"] = pt or "핵심 타깃이 검색하는 기기·요일 정보가 이번 분석에서 수집되지 않아, 운영 데이터로 확인한 뒤 예산을 집중합니다."

    # 공략 키워드
    if t1:
        c["targets.killer"] = (f"이 전략은 검색 수요는 있으면서 경쟁이 덜한 키워드부터 첫 페이지에 오르는 방식입니다. {store}에는 {j(tnames, '가')} 1순위입니다. "
                               "검색량이 크면서도 경쟁이 심하지 않아, 이 키워드로 먼저 노출과 리뷰를 쌓은 뒤 다음 장의 연관 키워드로 넓혀 갑니다.")
    else:
        c["targets.killer"] = ("이번 분석에서는 이 상품을 사려는 손님이 쓰는 키워드 가운데 검색량을 확인한 것이 없었습니다. "
                               "검색량만 많은 엉뚱한 키워드를 넣지 않고, 용량·용도·대상처럼 상품을 자세히 나타내는 말을 묶어 상품명에 넣겠습니다.")
    # 2026-12-17 대표 「고치자」 — 화살표로 늘어놓은 「공략 → 연관 → 대형」 · 회사 안에서 쓰는 「분석 키워드」 · 「1페이지 점령」 · 「퍼널」 ·
    #   「전환 임계점」을 광고주가 읽는 말로 풀었다. 순위 · 노출을 말하는 칸은 그대로 그 말을 담아 순위 미확인 때 잠기는 칸이 바뀌지 않는다(시험).
    c["expand.killer"] = (f"키워드는 한 번에 다 잡는 것이 아니라 순서가 중요합니다. 공략 키워드에서 연관 키워드로, 다시 검색이 아주 많은 키워드로 "
                          f"차례로 넓혀 가야 같은 예산으로 가장 많은 구매와 노출을 만들 수 있습니다. "
                          f"이번에 살펴본 키워드 {j(_q(kw), '는')} 상품명에 그대로 두고, 연관 키워드는 2단계에서 넓힙니다.")
    c["oppcost.lead"] = (f"{j(store, '은')} 리뷰와 상세페이지라는 '전환 자산'을 이미 갖추고 있어, 노출만 열리면 매출로 이어질 준비가 된 상태입니다."
                         if fl.get("trustOk") and gap else
                         f"{store}의 성장 여지는 노출·전환·재구매 세 축을 함께 운영할 때 가장 크게 열립니다.")
    return c


# ───────────────────────── ② AI 문장 · 검사 ─────────────────────────

def _fit_only(items):
    return [p for p in items or [] if isinstance(p, dict) and p.get("fit") is not False]


def safe_facts(f):
    """AI 에 보여 주고 숫자 검사에 쓰는 사실값 — 탈락 키워드(keywords.excluded)와 이 상품에 안 맞는 인기어·급상승어를 뺀다.
    ⚠️ 보여 주지 않아야 AI 가 그 말을 쓰지 않고, 숫자 허용 목록에서도 빠져 '387,900' 같은 검색량이 문장에 못 들어온다."""
    out = {k: v for k, v in (f or {}).items() if k != "ai"}
    kws = dict(out.get("keywords") or {})
    kws.pop("excluded", None)
    kws.pop("banned", None)          # 문장 검사용 전체 탈락 목록 — AI 에 보여 주지 않는다
    kws.pop("excludedTotal", None)   # 탈락 개수는 문장에 쓸 숫자가 아니다
    out["keywords"] = kws
    dl = dict(out.get("datalab") or {})
    if dl:
        dl["categoryPopular"] = _fit_only(dl.get("categoryPopular"))
        dl["rising"] = _fit_only(dl.get("rising"))
        out["datalab"] = dl
    return out


def _today(f):
    for s in (_get(f, "keywords.gate.date"), str(f.get("generatedAt") or "")[:10]):
        try:
            return date.fromisoformat(s)
        except Exception:
            continue
    return date.today()


def _banned_keywords(f):
    """문장에 나오면 안 되는 키워드 — 적합도 탈락 **전부**(정보 탐색어 제외) + 이 상품에 안 맞는 인기어·급상승어.
    ⚠️ 화면 표시용 excluded 는 검색량 상위 60개뿐이다 — 그것만 보면 61번째 이후 탈락어가 검사를 빠져나간다.
    단 허용 키워드(공략·확장·메인·맞는 인기어) 안에 글자로 들어 있는 것은 빼 둔다(오탐 방지).

    돌려주는 말은 **키워드 열쇠**(keyword_fit.kw_key — 글자 폭 · 공백 · 대소문자를 맞춘 것)다. 문장도 같은 열쇠로 바꿔 찾는다(validate · keyword_fit.key_in_text).
    탈락한 말은 어느 표기로 적어도 같은 말이다 — 관련어 '…패딩AB' 가 탈락했으면 문장의 '…패딩ＡＢ'(전각)도 걸린다.
    (독립 확인 9차: 관련어 줄을 열쇠로 합치면서 두 번째 표기가 이 목록에서 빠져, 그 표기로 쓴 문장이 지나갔다.)"""
    kws = f.get("keywords") or {}
    dl = f.get("datalab") or {}
    # keywords.banned = 탈락 전부(표시 한도와 무관). 없으면(판본 2 초기 묶음) excluded 만으로 본다.
    bad = list(kws.get("banned") or [])
    bad += [x.get("keyword") for x in kws.get("excluded") or [] if x.get("reason") != "info_intent"]
    bad += [p.get("keyword") for p in (dl.get("categoryPopular") or []) + (dl.get("rising") or [])
            if isinstance(p, dict) and p.get("fit") is False]
    allowed = [_get(f, "main.keyword", "")] + [t.get("keyword") for t in kws.get("targets") or []]
    allowed += [x.get("keyword") for g in (kws.get("groups") or {}).values() for x in g or []]
    allowed += [p.get("keyword") for p in _fit_only(dl.get("categoryPopular")) + _fit_only(dl.get("rising"))]
    allowed_k = [keyword_fit.kw_key(a) for a in allowed if a]
    out = []
    for b in bad:
        k = keyword_fit.kw_key(b)
        if len(k) >= 2 and not any(k in a for a in allowed_k) and k not in out:
            out.append(k)
    return out


def _allowed_numbers(f):
    """문장에 나와도 되는 숫자 — 사실값에서 나온 것과 늘 쓰는 고정 숫자."""
    nums = set()

    def walk(x):
        if isinstance(x, dict):
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
        elif isinstance(x, bool):
            return
        elif isinstance(x, (int, float)):
            nums.add(_norm_num(x))
        elif isinstance(x, str):
            for m in re.findall(r"\d[\d,]*(?:\.\d+)?", x):
                nums.add(_norm_num(m))
    walk(safe_facts(f))
    # 늘 쓰는 고정 숫자(단계·기간·임계점) — 사실값이 아니라 제안서 원고의 숫자다.
    for k in (1, 2, 3, 4, 5, 12, 30, 90, 100, 40, 200, 300):
        nums.add(str(k))
    return nums


def _norm_num(x):
    s = str(x).replace(",", "")
    try:
        v = float(s)
        return str(int(v)) if v == int(v) else str(round(v, 1))
    except Exception:
        return s


def validate(ai, f, base=None):
    """AI 결과에서 쓸 수 있는 칸만 고른다. (통과한 칸 dict, 버린 칸과 이유 list).

    ``base`` 는 규칙 문장(없으면 여기서 만든다) — 순위 미확인을 다루는 칸을 가리는 데 쓴다."""
    ok, bad = {}, []
    if not isinstance(ai, dict):
        return ok, [("*", "형식")]
    allowed = _allowed_numbers(f)
    store = _get(f, "store.name", "") or ""
    banned_kw = _banned_keywords(f)
    today = _today(f)
    # 판본 3 사실값에서만 본다 — 순위를 못 쟀는가 · 상품명을 모르는가(옛 사실값은 이 구분이 없어 종전대로).
    v3 = (f.get("version") or 0) >= 3
    rank_unknown = is_rank_unknown(f)
    name_unknown = v3 and not _get(f, "product.name")
    if rank_unknown and rank_unknown_rules_only():
        return ok, [(str(k), "순위 미확인 — 규칙 문장만") for k in ai]
    locked = rank_locked(base if base is not None else template(f)) if rank_unknown else set()
    for key, val in ai.items():
        if key not in FIELDS:
            bad.append((key, "모르는 칸"))
            continue
        if not isinstance(val, str) or not val.strip():
            bad.append((key, "빈 값"))
            continue
        v = re.sub(r"\s+", " ", val).strip()
        if len(v) > FIELDS[key] * 1.15:
            bad.append((key, "너무 김"))
            continue
        if any(w in v for w in _BANNED):
            bad.append((key, "금지어"))
            continue
        if any(w in v for w in _PLAIN_BANNED):
            bad.append((key, "어려운 말"))
            continue
        if re.search(r"\d[\d,]*\s*(만\s*원|억|천\s*원)", v):
            bad.append((key, "금액"))
            continue
        strange = [m for m in re.findall(r"\d[\d,]*(?:\.\d+)?", v) if _norm_num(m) not in allowed]
        if strange:
            bad.append((key, "낯선 숫자 " + ",".join(strange[:3])))
            continue
        if "<" in v or ">" in v:
            bad.append((key, "태그"))
            continue
        vn = keyword_fit.nospace(v)
        # 탈락 키워드는 키워드 열쇠로 찾는다(폭만 다르게 적은 것도 같은 말) — 그 밖의 문장 검사는 종전 꼴(vn)로 본다.
        # 영문 낱말은 통째로 견준다 — 탈락어 'ml' · 'ab' 가 'HTML' · 'TABLET' 안에서 걸리지 않는다(keyword_fit.key_in_text · 2026-12-15).
        kt = keyword_fit.key_text(v)
        hit = next((b for b in banned_kw if keyword_fit.key_in_text(b, kt)), None)
        if hit:
            bad.append((key, "탈락 키워드 " + hit))
            continue
        if key in locked:
            bad.append((key, "순위 미확인 칸"))
            continue
        if rank_unknown and rank_state_said(vn, quote=key.startswith("voc.hook")):
            bad.append((key, "순위 언급"))
            continue
        if name_unknown and name_claimed(vn):
            bad.append((key, "상품명 단정"))
            continue
        # 지난·너무 먼 시즌 — 리뷰 인용 칸(voc.*)은 구매자 원문이라 뺀다.
        if not key.startswith("voc."):
            sw = next((w for w, _ in keyword_fit.SEASON_WORDS if w in vn and not keyword_fit.season_ok(w, today)), None)
            if sw:
                bad.append((key, "시즌 " + sw))
                continue
        ok[key] = v
    return ok, bad


def prompt(f, base):
    facts = safe_facts(f)
    today = _today(f).isoformat()
    return (
        "너는 온라인 쇼핑몰 마케팅 대행사의 제안서 작성자다. 아래 [사실값]만 근거로, [초안]의 각 칸을 "
        "고객(판매자)에게 보내는 제안서 문장으로 더 자연스럽고 설득력 있게 다시 써라.\n"
        "규칙:\n"
        "1) 존댓말(~습니다/~입니다). 과장·단정 금지. '보장','반드시','확실히','100%' 금지.\n"
        "2) 숫자는 [사실값]에 있는 숫자만 쓴다. 새 숫자·추정 수치를 만들지 마라. 금액(만원·억)은 쓰지 마라.\n"
        "3) 사실값에 없는 내용(경쟁사 이름, 판매량, 매출)은 쓰지 마라. 모르는 것은 쓰지 말고 넘어가라.\n"
        "4) 칸 이름은 [초안]과 똑같이, 각 칸 길이는 초안과 비슷하게. HTML 태그 금지.\n"
        "5) voc.hook*.t 는 실제 리뷰 표현을 살린 짧은 광고 문구(두 줄 이내)로 쓴다.\n"
        "6) JSON 객체 하나만 출력한다. 설명·코드블록 금지.\n"
        f"7) 오늘(제안서 생성일)은 {today}이다. 생성일 이전에 이미 지난 기념일·행사를 '다가온다'·'앞두고'로 쓰지 마라. "
        "시즌을 말하려면 생성일 뒤로 가까운 것만 쓴다(예: 11월 중순이면 크리스마스·연말·설).\n"
        "8) 공략 키워드로 언급하는 말은 facts.keywords.targets 에 있는 것만 쓴다. 그 밖의 키워드를 상품명에 넣으라고 쓰지 마라. "
        "카테고리 인기어(datalab.categoryPopular)는 시장 지표일 뿐 상품명 처방이 아니다.\n"
        "9) facts 에 없는 숫자는 쓰지 마라.\n"
        "10) facts.rank.status 가 '미확인'이면 이번 분석에서 쇼핑 검색 순위를 **재지 못한** 것이다. 순위·노출·유입(방문자·클릭·검색 결과에서의 위치)을 "
        "**아예 말하지 마라** — '미노출'·'노출이 부족하다'(없다)도, '노출을 확보했다'·'방문자가 많다'·'1페이지에 있다'(있다)도, "
        "'노출을 늘리겠다'(계획)도 쓰지 않는다. 그 주제는 [초안] 문장이 맡는다: [초안]에서 순위·노출·유입을 말하는 칸은 초안 문장을 그대로 두고, "
        "그 밖의 칸은 리뷰·상세페이지·가격·키워드·시즌처럼 사실값이 있는 것만으로 쓴다.\n"
        "11) facts.product.name 이 없으면 상품명을 모르는 것이다. '상품명에 ○○가 없다'·'빠져 있다'고 쓰지 마라.\n"
        "12) facts.datalab.monthsSource 가 'search'면 월별 지수는 네이버 통합검색 검색량 추이다('검색량'이라고 쓴다). "
        "'shopping'이면 쇼핑 클릭 추이다('쇼핑 클릭'이라고 쓴다).\n"
        "13) facts.seo.partial 이 있으면 SEO 점수는 거기 적힌 항목(상품명·순위)을 못 받은 채 계산된 값이다. "
        "그 점수를 두고 '낮다'·'개선이 필요하다'·'부족하다'고 평가하지 마라. 점수를 쓰려면 숫자만 쓴다.\n"
        "14) 광고주가 바로 읽는 쉬운 말로 쓴다. 화살표(→)로 단계를 늘어놓지 말고 문장으로 풀어 쓴다. "
        "'점령'·'영토'·'퍼널'·'임계점'·'분석 키워드' 같은 말은 쓰지 마라(키워드는 '이번에 살펴본 키워드'라고 쓴다).\n\n"
        "[사실값]\n" + json.dumps(facts, ensure_ascii=False) + "\n\n"
        "[초안]\n" + json.dumps(base, ensure_ascii=False)
    )


def _parse_json(text):
    t = (text or "").strip()
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t)
    i, j = t.find("{"), t.rfind("}")
    if i < 0 or j <= i:
        return None
    try:
        return json.loads(t[i:j + 1])
    except Exception:
        return None


def generate(f, api_key=None, client=None, model=MODEL, timeout=90):
    """규칙 문장 + (가능하면) AI 문장. AI 가 실패해도 규칙 문장은 그대로 돌려준다.

    돌려주는 것: {"copy": {...}, "source": {"ai": [칸...], "template": [칸...]}, "aiProblems": [...]}
    """
    base = template(f)
    result = {"copy": dict(base), "source": {"ai": [], "template": sorted(base)}, "aiProblems": []}
    if is_rank_unknown(f) and rank_unknown_rules_only():
        result["aiProblems"].append("순위 미확인 — 규칙 문장만 사용(AI 문장을 쓰려면 " + RANK_UNKNOWN_COPY_ENV + "=filter)")
        return result
    if client is None and not api_key:
        result["aiProblems"].append("AI 키 없음 — 규칙 문장만 사용")
        return result
    try:
        if client is None:
            import anthropic   # 게이트에는 없다 — 여기서만 부른다
            client = anthropic.Anthropic(api_key=api_key, timeout=timeout)
        msg = client.messages.create(
            model=model, max_tokens=6000,
            messages=[{"role": "user", "content": prompt(f, base)}],
        )
        text = "".join(getattr(b, "text", "") for b in getattr(msg, "content", []) or [])
        ai = _parse_json(text)
        if ai is None:
            result["aiProblems"].append("AI 응답을 JSON 으로 읽지 못함")
            return result
        good, bad = validate(ai, f, base)
        result["copy"].update(good)
        result["source"]["ai"] = sorted(good)
        result["source"]["template"] = sorted(k for k in base if k not in good)
        result["aiProblems"] = [f"{k}: {why}" for k, why in bad][:30]
    except Exception as e:   # AI 가 죽어도 제안서는 나온다
        result["aiProblems"].append(f"AI 호출 실패: {type(e).__name__}")
    return result
