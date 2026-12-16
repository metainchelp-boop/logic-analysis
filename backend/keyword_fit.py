"""키워드 적합도 판정 — 이 키워드가 **이 상품을 찾는 말**인가 (2026-11-16).

⚠️ **왜 만들었나 (2026-11-13 초콜릿 판매자 제안서 사고)**
   파베초콜릿 판매자 제안서에 공략 키워드로 '빼빼로'(월 387,900)·'수제빼빼로'가 올라가
   요약 숫자 · 상품명 처방(「앞 30자에 '빼빼로'를 넣기」) · 키워드 확장 장표가 전부 빼빼로로 채워졌다.
   상품명 첫 키워드 '생초콜릿'은 한 번도 나오지 않았다.
   원인 = 연관어를 **검색량·경쟁강도로만** 골랐고, 그 말이 이 상품을 찾는 말인지 보는 단계가 없었다.

⚠️ **특정 단어 블랙리스트로 막지 않는다.** '빼빼로'가 빠지는 것은 아래 일반 규칙의 결과다
   (빼빼로에는 핵심 명사 '초콜릿'이 없다 → no_core). 한우·홍삼·베이글·도루묵에서도 같은 코드가 돈다.

판정 순서(후보 하나마다, 먼저 걸린 사유 하나를 돌려준다)
  1 modifier_only     수식어·단위를 떼면 2자 미만      ('수제선물세트')
  2 noise             흔한 무관 노이즈                 ('당근마켓')
  3 no_core           핵심 명사를 포함하지 않음        ('빼빼로' ← 파베초콜릿)
  4 low_overlap       상품명·태그·카테고리와 글자 겹침 부족
  5 season_passed     시즌어인데 생성일 기준 2~75일 창 밖('빼빼로데이' ← 11/13)
  6 competitor_brand  타사 스토어·브랜드명 포함        ('예시네무뼈닭발')
  7 other_form        다른 형태 상품                   ('토마토주스' ← 방울토마토 · '사리곰탕' ← 곰탕)
  ─ other_variety     같은 종류의 다른 상품            ('화이트초콜릿' ← 파베초콜릿 · '닭곰탕' ← 한우곰탕)
  ─ 통과한 것 중 —
  8 info_intent       정보 탐색어 — 공략 키워드(상품명·광고)에서만 빼고 groups.info 로 보낸다

⚠️ **표기** — 같은 말을 다르게 적었다고 판정이 달라지면 안 된다. 키워드와 상품 정보는 **글자 폭을 먼저 맞춘 뒤**(NFKC) 나누고 · 떼고 · 견준다
   (_kw · _pf · _leaf). 키워드끼리 같은 말인지는 kw_key 로 본다 — 판정 결과를 고르는 쪽(proposal_facts · /api/keywords/fit)도 같은 열쇠를 쓴다.
   한계 — 맞추는 것은 글자 폭 · 호환 글자('㎝') · 공백 · 대소문자까지다. 목록 밖 단위('28센티')와 목록 밖 구분 기호('사각-냄비')는 맞추지 않는다(시험에 적어 둠).

⚠️ **낱말 사이에 걸쳐 생긴 글자** (2026-12-15) — 관련어는 붙여 적혀 들어온다. '발효능이버섯' 에는 사전 낱말 '효능' 이 보이지만
   그 글자는 '발효' 의 끝과 '능이버섯' 의 처음이다. 글자만으로는 낱말 경계를 알 수 없고, 이 모듈이 **확실히 아는 낱말은 메인 키워드 하나**다.
   그래서 후보가 **「앞말 + 메인 키워드 (+ 규격)」 꼴**일 때만 그 메인 키워드 자리를 낱말로 믿고(_guarded), 그 앞 가장자리에 걸친
   사전 낱말(꾸밈말 · 정보 탐색어 표지)은 사전 낱말로 치지 않는다. 자리는 **받은 키워드 열쇠 그대로**에서 본다(무엇을 떼어 낸 뒤의 꼴에서 보지 않는다).
   공백은 근거로 쓰지 않는다(띄어 적든 붙여 적든 같은 결과).
   · 믿는 조건은 좁다 — 메인 키워드 뒤에 규격(숫자 · 단위) 말고 다른 글자가 있거나(꾸밈말도 안 된다 · '발효능이버섯라면' ·
     '기모원단후기모음' ← 기모 · '학습지비교재구매' ← 교재), 메인 키워드가 후보에 두 번 이상 나오거나, 사전 낱말이 메인 키워드의 뒤 끝을
     넘어가거나('냉장고추천' ← 고추), 걸친 사전 낱말이 메인 키워드보다 길거나('가격비교구매' ← 교구), 걸친 사전 낱말 바로 앞 글자가
     꾸밈말 · 규격과 함께 떨어져 나가면('효능이버섯' · '국산효능이버섯' · '모형산국산효능이버섯') **종전 그대로**다(모르면 종전대로 — 빠지는 쪽).
   · 메인 키워드 **안에 통째로** 든 정보 탐색어 표지('유모차이불' 의 '차이' · '다이어트도시락' 의 '다이어트')는 표지로 치지 않는다
     (2026-12-15 대표 「추천대로」 · _protected). 메인 키워드는 이 모듈이 확실히 아는 낱말이라 그 안의 글자는 메인 키워드의 것이다.
     「뜻(의미)」이 아닌 말 속의 '뜻'('따뜻한' · '뜨뜻한' · '뜻깊은' · '뜻밖') 도 표지로 치지 않는다(NOT_MEANING_WORDS).
     표지를 **세는 곳**(has_marker)과 **떼는 곳**(_drop_words — 붙은 말 · 같은 종류의 다른 상품 검사)이 같은 규칙을 쓴다.
     세는 곳은 **받은 열쇠** 그대로의 자리를 본다. 떼는 곳에서 메인 키워드 자리는 붙은 말 검사가 메인 키워드를 찾는 꼴(꾸밈말 · 규격을 뗀 꼴)의
     자리를 본다 — 그 검사에서는 메인 키워드 안의 시즌어('성탄 다이어트도시락' 의 '성탄')도 떼지 않는다. 메인 키워드가 부서지면 붙은 말 검사를
     건너뛰어 다른 형태 · 다른 대상 상품('…라면' · '유아 …' · '반려견 유모차 프리미엄 이불')이 공략 키워드로 들어온다.
     「뜻」이 아닌 말 자리는 떼는 곳에서도 세는 곳과 같이 **받은 열쇠**에서 본다 — 꾸밈말 · 시즌어를 떼고 나서 새로 붙은 '따뜻'('따 성탄 뜻한' ·
     '따 수제 뜻한')은 보호하지 않는다(종전대로 '뜻' 을 뗀다). 떼는 곳의 보호 자리는 시즌어 · 정보 탐색어를 떼기 전에 한 번만 정한다(_drop_season_info).
     꾸밈말 떼기(strip_modifiers)는 바꾸지 않았다 — 메인 키워드도 같은 규칙으로 떼므로 서로 맞는다.

⚠️ 의존성 없음(표준 라이브러리만) — 배포 회귀 게이트가 fastapi 없이 import 한다.
⚠️ 참조 구현: 로컬 제안서 생성기 `proposal_local/facts.py`(덤프 107건 표본 검증). 규칙·사전은 그대로 옮겼고
   달라진 것은 ① 사유 코드를 돌려준다 ② 설·추석·수능은 연도별 실제 날짜표를 쓴다 둘뿐이다.
"""

import functools
import re
import unicodedata
from datetime import date, datetime

#: 판정 규칙이 바뀌면 올린다(묶음에 함께 저장 — 어느 규칙으로 걸렀는지 나중에 안다).
GATE_VERSION = 6   # 2: 같은 종류의 다른 상품(other_variety) · 시즌어는 상품명 처방에서 뺌(2026-11-16)
                   # 3: 다른 형태 판정 — 같은 형태의 다른 표기(주스·쥬스) · 끝 분류가 그 종류일 때의 종류 이름 꼬리('베이글빵')(2026-11-22)
                   # 4: 메인 키워드를 품은 말이라도 주재료·먹는 대상·면 이름이 다르면 다른 상품('닭곰탕' ← 한우곰탕)(2026-12-14)
                   # 5: 「앞말 + 메인 키워드」 꼴 후보에서 메인 키워드 앞 가장자리에 걸친 꾸밈말 · 정보 탐색어 표지는 낱말로 치지 않는다('발효능이버섯' 의 '효능')(2026-12-15)
                   # 6: 메인 키워드 안에 통째로 든 정보 탐색어 표지('유모차이불' 의 '차이') · 「뜻」이 아닌 말 속의 '뜻'('따뜻한') 은 표지로 치지 않는다(2026-12-15)

REASONS = {
    "modifier_only": "'수제'·'선물' 같은 꾸밈말뿐",
    "noise": "상품과 상관없는 흔한 말",
    "no_core": "상품 이름이 들어 있지 않음",
    "low_overlap": "상품명·태그·카테고리와 거의 겹치지 않음",
    "season_passed": "행사 날이 지났거나 아직 멂",
    "competitor_brand": "다른 판매자의 가게·브랜드 이름",
    "other_form": "다른 형태의 상품",
    "other_variety": "같은 종류의 다른 상품",
    "info_intent": "알아보는 말(체험단·블로그에 씀)",
}

# ── 키워드 분류 사전 ────────────────────────────────────────────────────────
# 관련도 판정 전에 후보에서 떼어내는 수식어(이것만 겹치는 것은 관련 있다고 보지 않는다 — '수제빼빼로' 사고 방지)
GENERIC_MODIFIERS = ["수제", "국내산", "국산", "추천", "선물세트", "선물", "세트", "맛있는", "매운", "프리미엄", "대용량", "당일",
                     "산지직송", "무료배송", "냉동", "냉장", "신선", "제철", "특가", "할인", "즉석", "간편", "홈", "가정용", "업소용",
                     "만들기", "레시피", "효능", "보관법", "손질", "주문", "구매", "가격", "온라인", "배송", "택배", "인기", "베스트",
                     "유명", "맛집", "브랜드", "정품", "도매", "소매", "벌크", "박스", "묶음", "소포장", "실속", "고급", "명품", "답례품"]
# 시즌어: 문자열 → 날짜 규칙. 오늘 기준 SEASON_MIN_DAYS~SEASON_WINDOW_DAYS 일 남았을 때만 통과.
#   고정일은 (월, 일), 해마다 바뀌는 날은 _VARIABLE_DATES 표를 쓴다.
SEASON_WORDS = [("빼빼로데이", (11, 11)), ("빼빼로", (11, 11)), ("수능", "수능"), ("발렌타인", (2, 14)), ("화이트데이", (3, 14)),
                ("크리스마스", (12, 25)), ("성탄", (12, 25)), ("할로윈", (10, 31)), ("어버이날", (5, 8)), ("스승의날", (5, 15)),
                ("설선물", "설"), ("설날", "설"), ("추석", "추석"), ("신년", (1, 1)), ("졸업", (2, 15)), ("입학", (3, 2))]
SEASON_WINDOW_DAYS = 75
SEASON_MIN_DAYS = 2   # 당일·전날은 이미 늦다(대표 확정 2026-11-16 「지시서 그대로 2일」)
# 해마다 날짜가 바뀌는 날(양력). 서버에 공휴일 자료가 없어 표로 둔다 — 2031년부터는 아래 _FALLBACK 을 쓰니 표를 늘릴 것.
#   ⚠️ 수능: 2026(2027학년도)은 11/19 다(평가원 시행계획). 지시서의 11/13 은 2025년 날짜였다.
_VARIABLE_DATES = {
    "설": {2026: (2, 17), 2027: (2, 7), 2028: (1, 27), 2029: (2, 13), 2030: (2, 3)},
    "추석": {2026: (9, 25), 2027: (9, 15), 2028: (10, 3), 2029: (9, 22), 2030: (9, 12)},
    "수능": {2025: (11, 13), 2026: (11, 19)},
}
_FALLBACK = {"설": (2, 1), "추석": (9, 25), "수능": (11, 15)}   # 표에 없는 해 — 임시값
# 상품과 무관한데 글자가 겹치는 흔한 노이즈(앱·타 브랜드명)
NOISE_WORDS = ["당근마켓", "패딩", "k2", "k95", "부업", "가볼만한곳"]
# 정보 탐색 의도어 — 구매 의도가 없어 '공략 키워드'(상품명·광고)에는 넣지 않고 groups.info(체험단·블로그)로만 보낸다
INFO_INTENT_WORDS = ["레시피", "만들기", "만드는법", "효능", "칼로리", "보관법", "보관방법", "손질", "요리법", "먹는법", "맛집",
                     "부작용", "차이", "유래", "뜻", "고르는법", "삶는법", "굽는법", "다이어트"]
# 경쟁 스토어·브랜드명에서 떼어낼 꼬리말(남은 2자 이상이 후보에 들어 있으면 타사 브랜드 키워드로 보고 제외)
_BRAND_SUFFIXES = ["주식회사", "(주)", "㈜", "정과", "식품", "푸드", "농원", "농장", "수산", "축산", "상회", "마켓", "스토어", "연구소",
                   "몰", "샵", "숍", "마을", "본가", "직판장", "유통", "에프엔비", "f&b", "산업", "컴퍼니", "코리아"]
# 다른 형태 상품·요리 이름(11-13 방울토마토 판매자 실측: 대추방울토마토에 '토마토마리네이드'·'토마토주스'·'토마토요리'가 공략 키워드로 올라옴)
OTHER_FORM_WORDS = ["마리네이드", "주스", "쥬스", "즙", "잼", "요리", "소스", "샐러드", "피클", "스프", "수프", "케첩", "케찹", "말랭이",
                    "칩", "파스타", "카레", "장아찌", "분말", "가루", "효소", "음료", "라떼", "볶음", "무침", "조림", "찜", "청", "차", "전", "국",
                    "탕", "빵", "떡", "튀김", "스무디", "에이드", "식초", "와인", "막걸리"]
# 같은 형태를 가리키는 다른 표기 — 상품 쪽에 이것이 있으면 이미 그 형태의 상품이다('토마토주스' 파는 집의 '토마토쥬스').
_FORM_SAME_SPELLING = {"주스": ("쥬스",), "쥬스": ("주스",), "케첩": ("케찹",), "케찹": ("케첩",),
                       "스프": ("수프",), "수프": ("스프",)}
# 한 글자 「종류 이름」 꼬리 — 'X빵'·'X차'·'X떡' 은 X 가 그 종류의 하나일 때 같은 상품을 부르는 말이다('베이글빵' = 베이글).
#   X 가 그 종류인지는 글자만으로 알 수 없다('쌀빵' ← 쌀 은 재료에서 만든 다른 상품). 그래서 **종류 이름 사전**으로 보되,
#   근거는 **상품의 실제 끝 분류**다: 카테고리 끝 분류(를 '/'·'·' 로 나눈 조각)가 사전에 있는 종류 이름과 **정확히 같고**,
#   후보가 메인 키워드를 통째로 품었을 때만 같은 형태로 본다.
#   ⛔ 카테고리 윗단계('과자/베이커리')는 근거가 아니다 — 초콜릿·쿠키도 그 밑에 있다('파베초콜릿빵' 은 다른 형태).
#   ⛔ 메인 키워드가 사전에 있다는 것도 근거가 아니다 — 맛·재료 이름일 수 있다('얼그레이 쿠키' 의 '얼그레이차',
#      '인절미 스낵' 의 '인절미떡' 은 다른 형태). 둘 다 교차검증에서 재현된 회귀다.
#   ⚠️ 끝 분류가 없거나 사전에 없는 종류면 종전처럼 탈락한다(영업자 화면 「제외된 키워드」에 사유와 함께 보인다).
_FORM_KINDS = {
    "빵": ("베이글", "바게트", "크루아상", "크로와상", "치아바타", "깜빠뉴", "캄파뉴", "브리오슈", "포카치아",
           "스콘", "머핀", "도넛", "도너츠", "카스테라", "카스텔라", "프레첼", "프레즐", "모닝롤"),
    "차": ("보이", "루이보스", "캐모마일", "카모마일", "페퍼민트", "히비스커스", "얼그레이", "우롱", "자스민", "재스민", "다즐링", "마테"),
    "떡": ("인절미", "송편", "백설기", "절편"),
}
# ── 메인 키워드를 통째로 품었어도 다른 상품인 말 (2026-12-14 영업팀 요청) ──────────────────────────
#   한우곰탕 판매자 제안서에 '닭곰탕'(월 35,010)이 공략 1순위로, '사리곰탕'·'아이곰탕'이 그 뒤로 올라왔다.
#   「메인 키워드를 품은 말은 통과」(부록 B · '플레인베이글')는 그대로 두고, **붙은 말**이 아래 셋 중 하나일 때만 다른 상품으로 본다.
#   ⛔ 금지어 목록이 아니다 — 판정은 언제나 상품 쪽(상품명·스토어명·태그·카테고리)과의 대조다. 그 말이 상품 쪽에 있으면 통과한다.
#   ① 주재료(고기)가 서로 다르다 — 상품 쪽에 주재료가 적혀 있고('한우'), 후보가 **다른** 주재료('닭')를 붙였다.
#      ⚠️ 상품 쪽에 주재료가 없으면 판정하지 않는다(모르는 것을 「다르다」고 하지 않는다).
#   ② 먹는 대상이 다르다 — 아기·강아지처럼 대상을 바꾸는 말이 붙었는데 상품 쪽에 그 대상이 없다('아이곰탕').
#   ③ 면·라면 이름이다 — 면을 뜻하는 말이 붙었는데 상품 쪽에 없다('사리곰탕' 은 라면이다).
#      ⚠️ 면 이름('라면'·'국수'·'우동' …)은 **뒤에 붙었을 때만** 면 요리다('곰탕라면' · '쌀국수' · '컵라면').
#         앞에 붙은 면 이름은 쓰임새를 말할 뿐 상품은 메인 키워드 그대로다('라면냄비'는 냄비 · '국수그릇'은 그릇 — 독립 확인 2차 L3).
#      ⚠️ '면' 한 글자도 **뒤에 붙었을 때만** 면 요리다('곰탕면'). 앞에 붙은 '면'은 소재(면수건 · 면행주 · 면티)다.
#      ⚠️ '사리'는 그 말 자체이거나 '○면사리'일 때만 본다('고사리나물'의 고사리는 나물이다). 앞뒤 어느 쪽이든 면이다('사리곰탕').
#   한 글자 말('닭'·'소'·'면')은 글자 겹침 오탐이 커서 **붙은 말이 정확히 그 글자일 때만** 본다.
MEAT_KINDS = (
    ("소", ("한우", "소고기", "쇠고기", "육우", "소")),
    ("돼지", ("흑돼지", "돼지", "한돈", "돈육", "돈")),
    ("닭", ("토종닭", "닭고기", "치킨", "영계", "닭")),
    ("오리", ("오리",)),
    ("염소·양", ("흑염소", "염소", "양고기", "양")),
)
#: 먹는 대상 — 같은 묶음 안의 말은 같은 대상이다(상품 쪽에 '강아지'가 있으면 '애견○○'도 같은 상품).
AUDIENCE_GROUPS = (
    ("아기", "아이", "유아", "어린이", "이유식"),
    ("강아지", "반려견", "애견", "펫"),
    ("고양이", "반려묘"),
)
#: 면 요리 이름(두 글자 이상) — 뒤에 붙으면 늘 면, 앞에 붙으면 쓰임새가 분명할 때만 빼고 면(_noodle_word · _front_noodle_is_dish). '사리'·'면'은 글자 겹침 오탐이 커서 따로 본다.
NOODLE_WORDS = ("컵라면", "칼국수", "라면", "국수", "우동")

#: 숫자와 그 뒤에 붙은 단위 — 꾸밈말로 뗀다. 글자 폭을 맞춘 글(_kw)에 쓴다('２０ｃｍ' · '20㎝' 도 '20cm' 로 읽힌 뒤 떨어진다).
#: '인용'('2인용 냄비' · '냄비 2인용')은 크기를 말하는 꾸밈말이다 — 앞에 쓰든 뒤에 쓰든 같은 상품이다(독립 확인 7차 L3).
_UNIT_RX = re.compile(r"\d+(?:\.\d+)?\s*(?:kg|g|ml|l|개입|개|팩|병|box|박스|인분|인용|매|장|cm|mm)?", re.I)
_SPLIT_RX = r"[\s,/·()\[\]]+"


# ───────────────────────── 작은 도구 ─────────────────────────

def _nfc(s):
    return unicodedata.normalize("NFC", s) if isinstance(s, str) else s


def nospace(s) -> str:
    """공백을 떼고 소문자로 — **문장**을 볼 때 쓴다(proposal_copy 의 AI 문장 검사). 글자 폭은 건드리지 않는다(종전 동작 그대로)."""
    return re.sub(r"\s+", "", _nfc(str(s or ""))).lower()


def _nfkc(s):
    """글자 폭·모양만 다른 글자를 한 가지로 — 전각 숫자 '２' → '2' · 'ｃｍ' → 'cm' · '㎝' → 'cm'."""
    return unicodedata.normalize("NFKC", s) if isinstance(s, str) else s


def _kw(s) -> str:
    """**키워드 · 상품 정보**를 견줄 때 쓰는 꼴 — 글자 폭·모양을 맞추고(NFKC) 공백을 떼고 소문자로.

    이 모듈의 판정은 모두 이 꼴로 본다 — 같은 말을 폭만 다르게 적었다고 판정이 달라지면 안 된다
    (독립 확인 7차 L3 — '스텐 냄비 20cm' 는 통과하고 '스텐 냄비 20㎝' · '２０ｃｍ' 는 빠졌다. 단위를 떼는 자리가 폭을 맞추기 전이었다).
    폭을 **먼저** 맞춘다 — 그 뒤에 공백을 떼고 소문자로 바꾼다('Ａ' → 'A' → 'a')."""
    return re.sub(r"\s+", "", _nfkc(str(s or ""))).lower()


def kw_key(s) -> str:
    """키워드끼리 **같은 말인지** 볼 때 쓰는 열쇠(_kw 와 같다) — 이 모듈 밖(제안서 재료 · 직원 화면 응답)도 이것으로 견준다.

    판정기는 폭을 맞춰 보는데 그 결과를 고르는 쪽(중복 빼기 · 메인 키워드 빼기 · 상품명에 이미 있는지)이 원문 그대로 견주면
    같은 규격이 두 줄로 나가고, 메인 키워드 자신이 「맞지 않는 말」이 된다(독립 확인 8차 L3)."""
    return _kw(s)


def text_key(s) -> str:
    """글자 폭과 대소문자만 맞춘 글(공백은 둔다) — 글자 수를 세는 자리에만 쓴다(상품명 앞 30자).
    ⚠️ 키워드를 판정하는 자리(정보 탐색어 표지 포함)는 kw_key 로 본다 — 공백을 두고 보면 같은 키워드가 띄어쓰기에 따라 갈린다(독립 확인 9차)."""
    return _nfkc(str(s or "")).lower()


# ── 낱말 사이에 걸쳐 생긴 글자 가리기 (2026-12-15 · 모듈 머리말 참고) ──

#: 제안서 재료(proposal_facts)가 「정보 갈래」로 보는 표지 — 구매까지 거리가 먼 말. 목록은 여기 하나만 둔다(proposal_facts._INFO_MARKERS 가 이것을 쓴다).
#: 낱말 경계를 볼 때 판정기도 이 목록을 함께 본다 — 판정기와 제안서 재료가 메인 키워드 자리를 서로 다르게 믿으면 같은 후보가 자리에 따라 갈린다.
INFO_MARKERS = ("추천", "후기", "비교", "순위", "종류", "효능", "효과", "방법", "차이", "만들기",
                "레시피", "뜻", "가격비교", "브랜드", "랭킹", "best", "BEST")

#: 메인 키워드 자리를 믿을지 볼 때 견주는 사전 낱말 전부(열쇠 꼴) — 꾸밈말 · 정보 탐색어 · 정보 갈래 표지.
_EDGE_WORDS = tuple(dict.fromkeys(w for w in (_kw(x) for x in (*GENERIC_MODIFIERS, *INFO_INTENT_WORDS, *INFO_MARKERS)) if w))


#: 「뜻」을 품었지만 「뜻(의미)」을 묻는 말이 아닌 낱말 — 이 낱말 안의 '뜻' 은 정보 표지로 치지 않는다(2026-12-15 대표 「추천대로」 · '따뜻한 이불').
#: 열쇠 꼴(공백 없음)로 적는다. 늘릴 때는 「뜻」 앞뒤에 붙어 다른 뜻이 되는 말만 넣는다('뜻풀이' 는 의미를 묻는 말이라 넣지 않는다).
NOT_MEANING_WORDS = ("따뜻", "뜨뜻", "뜻깊", "뜻밖")


def _protected(s: str, main=None) -> list:
    """열쇠 꼴 글 s 에서 **표지로 치지 않는 자리** [(처음, 끝)] — 이 안에 통째로 든 표지는 표지가 아니다(2026-12-15).
      · 메인 키워드가 놓인 자리 — 적은 그대로의 열쇠(_kw)와 다른 판정이 쓰는 꼴(main_forms) 둘 다, 두 글자 이상일 때만. 몇 번 나오든 모두.
      · NOT_MEANING_WORDS 가 놓인 자리 — main 과 상관없이 늘.
    걸쳐 놓인 표지(자리 밖으로 한 글자라도 나간 것)는 여기서 가리지 않는다 — 앞 가장자리에 걸친 것은 _guarded 의 몫이다."""
    return _main_spans(s, main) + _nm_spans(s)


def _main_spans(s: str, main=None) -> list:
    """s 에서 메인 키워드가 놓인 자리 — 적은 그대로의 열쇠(_kw)와 main_forms 둘 다, 두 글자 이상일 때만. main 이 없으면 []."""
    forms = [f for f in dict.fromkeys([_kw(main), *main_forms(main)]) if len(f) >= 2] if main else []
    return [sp for f in forms for sp in _spans(s, f)]


def _nm_spans(s: str) -> list:
    """s 에서 NOT_MEANING_WORDS('따뜻' · '뜻깊' …)가 놓인 자리."""
    return [sp for f in NOT_MEANING_WORDS for sp in _spans(s, f)]


def _inside(i: int, j: int, spans) -> bool:
    """[i, j) 가 spans 가운데 하나 안에 통째로 드는가."""
    return any(a <= i and j <= b for a, b in spans)


def main_forms(keyword) -> list:
    """메인 키워드가 후보 안 어디에 놓였는지 찾을 때 쓰는 꼴 — 이 모듈의 다른 판정과 같은 「메인 키워드」다(꾸밈말 · 규격을 뗀 것, 다 떨어지면 적은 그대로).
    두 글자 이상일 때만 돌려준다(한 글자는 어디에나 걸린다 — 그때는 종전 그대로 글자 겹침으로 본다).
    꾸밈말을 떼지 않은 꼴은 쓰지 않는다 — 메인 키워드를 '배송 버섯' 처럼 꾸밈말로 시작해 적으면 진짜 꾸밈말('무료배송' + 버섯)이 걸친 글자로 보인다."""
    if not keyword:
        return []
    m = strip_modifiers(keyword) or _kw(keyword)
    return [m] if len(m) >= 2 else []


def _spans(s: str, w: str) -> list:
    """s 안에서 w 가 놓인 자리 [(처음, 끝)] — 서로 겹치는 자리도 모두."""
    out, i = [], (s.find(w) if w else -1)
    while i >= 0:
        out.append((i, i + len(w)))
        i = s.find(w, i + 1)
    return out


def _strip_plain(s: str) -> str:
    """열쇠 꼴 글에서 규격('20kg' · '10개입')과 범용 수식어를 뗀다(긴 것부터) — 종전의 떼기 그대로다."""
    s = _UNIT_RX.sub("", s)
    for m in sorted(GENERIC_MODIFIERS, key=len, reverse=True):
        s = s.replace(m, "")
    return s


def _strip_kept(s: str) -> list:
    """_strip_plain 과 똑같이 떼고, 남은 글자들의 **원래 자리**를 돌려준다 — ''.join(s[p] for p in _strip_kept(s)) == _strip_plain(s).
    '그 글자가 남았는가' 는 자리로 본다. 남은 글자를 글자 값으로 견주면 앞서 남은 같은 글자를 그 자리의 글자로 잘못 본다
    ('모형산국산' 에서 '국산' 의 '산' 은 떨어졌는데 '모형산' 의 '산' 이 끝에 남는다)."""
    gone = set()
    for m in _UNIT_RX.finditer(s):
        gone.update(range(m.start(), m.end()))
    pos = [p for p in range(len(s)) if p not in gone]
    for w in sorted(GENERIC_MODIFIERS, key=len, reverse=True):
        t = "".join(s[p] for p in pos)
        cut, k = set(), t.find(w)
        while k >= 0:                                     # str.replace 와 같이 왼쪽부터 겹치지 않게
            cut.update(range(k, k + len(w)))
            k = t.find(w, k + len(w))
        if cut:
            pos = [p for n, p in enumerate(pos) if n not in cut]
    return pos


@functools.lru_cache(maxsize=4096)
def _guarded(s: str, mains: tuple) -> tuple:
    """후보 열쇠 s 에서 **낱말로 믿는 메인 키워드 자리** ((처음, 끝), …) — 그 앞 가장자리에 걸친 사전 낱말은 낱말 사이에 걸쳐 생긴 글자로 본다.

    메인 키워드 자리 [a, b) 를 믿으려면 넷을 모두 채워야 한다(하나라도 아니면 믿지 않는다 = 종전 그대로 · 모르면 빠지는 쪽).
    메인 키워드가 후보에 **한 번만** 나올 때만 본다 — 두 번 이상이면 어느 자리가 낱말인지 가를 수 없다('수동제면기국수제면기' ← 제면기).
      ① 사전 낱말이 그 앞 가장자리에 걸쳐 있다 — 메인 키워드보다 앞에서 시작해 메인 키워드 안에서 끝난다(i < a < j)   '발[효|능]이버섯' · '나[비|교]구'
         (걸친 것이 없으면 가릴 것도 없다.)
      ② 앞 가장자리에 걸친 사전 낱말이 **모두** 메인 키워드보다 길지 않고, 그 바로 앞 글자가 앞말로 남는다
         (그 앞을 꾸밈말 · 규격 떼기 한 뒤에도 **그 자리의 글자**가 남는다 — 같은 글자 값이 아니라 같은 자리다: _strip_kept).
         '가격비교구매' 의 '가격비교'(← 교구)는 메인 키워드보다 길다 · '[효|능]이버섯' 은 앞 글자가 없다 ·
         '국산[효|능]이버섯' · '모형산국산[효|능]이버섯' 은 바로 앞 '산' 이 '국산' 과 함께 떨어진다 → 종전 그대로.
      ③ 메인 키워드 **뒤**에는 규격(숫자 · 단위)뿐이다(없어도 된다) — 「앞말 + 메인 키워드」 꼴. 꾸밈말도 안 된다.
         '기모원단후[기|모]음'(← 기모)의 뒤 '음' · '발효능이버섯라면' 의 뒤 '라면' 처럼 다른 글자가 있으면 믿지 않는다:
         진짜 표지('후기') + 뒷말('모음')의 첫 글자가 우연히 메인 키워드가 된 것과 가를 수 없다.
         뒤가 꾸밈말이어도 같다 — '학습지비[교|재]구매'(← 교재)의 뒤 '구매' 는 꾸밈말이지만 진짜 '비교' + '재구매' 와 가를 수 없다.
         뒤를 뗀 뒤 비는지로 보지 않는다 — '나비교구제2철' 은 숫자를 떼면 '제철' 이 새로 생겨 비어 버린다.
      ④ 사전 낱말이 메인 키워드의 뒤 끝을 넘어가지 않는다 — '냉장[고|추]천'(← 고추)의 '추천' 은 진짜 정보어가 대부분이다.
         ③ 에 들어 있어 따로 보지 않는다 — 뒤가 규격뿐이면 뒤 첫 글자는 숫자이고, 사전 낱말에는 숫자가 없다(시험에 적어 둠).
    자리는 받은 열쇠 그대로에서 본다 — 무엇을 떼어 낸 뒤 새로 맞닿아 생긴 글자('생선수제물회' → '생선물회' 의 '선물')는 보지 않는다(종전 그대로)."""
    out = []
    for m in mains:
        spans = _spans(s, m)
        if len(spans) != 1:                               # 한 번만
            continue
        for a, b in spans:
            if _UNIT_RX.sub("", s[b:]):                   # ③
                continue
            edge = False
            for w in _EDGE_WORDS:
                for i, j in _spans(s, w):
                    if i < a < j:                         # ① ②
                        kept = _strip_kept(s[:i])
                        edge = True if (edge is not None and j - i <= b - a and kept and kept[-1] == i - 1) else None
                    if edge is None:
                        break
                if edge is None:
                    break
            if edge:
                out.append((a, b))
    return tuple(out)


def _segments(s: str, mains) -> list:
    """후보 열쇠를 믿는 메인 키워드 자리의 앞뒤에서 나눈다 — [(토막, 믿는 메인 키워드 자리인가)]. 믿는 자리가 없으면 통째로 한 토막이다.
    사전 낱말은 **토막 안에서만** 찾고 뗀다 — 토막을 넘는 글자(앞 가장자리에 걸친 것)는 사전 낱말이 아니다."""
    spans = _guarded(s, tuple(mains)) if mains else ()
    if not spans:
        return [(s, False)]
    out, pos = [], 0
    for p in sorted({q for sp in spans for q in sp} | {len(s)}):
        if p > pos:
            out.append((s[pos:p], any(a <= pos and p <= b for a, b in spans)))
        pos = p
    return out


def has_marker(candidate, markers, main=None) -> bool:
    """후보에 표지가 **낱말로** 들어 있는가 — 표지(열쇠 꼴)는 키워드 열쇠에서 글자 겹침으로 찾는다.
    ``main``(메인 키워드)을 주면 믿는 메인 키워드 자리(_guarded)의 앞 가장자리에 걸친 것은 세지 않는다.
    보호 자리(_protected) 안에 통째로 든 표지도 세지 않는다 — 메인 키워드 안('유모차이불' 의 '차이' · main 을 줄 때만) ·
    「뜻」이 아닌 말 속의 '뜻'('따뜻한' · main 과 상관없이). 그 밖에는 글자 겹침 그대로다."""
    s = _kw(candidate)
    segs = _segments(s, main_forms(main)) if main else [(s, False)]
    keep = _protected(s, main)
    pos = 0
    for seg, _ in segs:
        for w in markers:
            if any(not _inside(pos + i, pos + j, keep) for i, j in _spans(seg, w)):
                return True
        pos += len(seg)
    return False


def _drop_words(x: str, words, main=None, keep=None, at=None) -> str:
    """x 에서 words 를 주어진 차례로 하나씩, 왼쪽부터 겹치지 않게 뗀다(종전의 ``for w in words: x = x.replace(w, "")`` 그대로).
    보호 자리 keep 안에 통째로 든 것은 떼지 않는다. 보호 자리가 없으면 종전과 한 글자도 같다.
    keep 을 주지 않으면 떼기 전 x 에서 정한다(_protected(x, main)). ``at`` 은 x 의 글자마다 keep 이 쓰는 자리(주지 않으면 x 의 자리 그대로)다 —
    떼기 전 글(받은 열쇠)의 자리로 keep 을 정해 두고 넘기면, 떼는 도중에 새로 붙어 생긴 말은 보호 자리가 되지 않는다.
    여러 사전(시즌어 → 정보 탐색어)을 한 번에 넘기면 보호 자리는 처음 x 에서 한 번만 정하고 끝까지 원래 자리째 둔다
    ('따 성탄 뜻한' 에서 '성탄' 을 떼고 붙은 '따뜻' 은 보호하지 않는다 — 독립 확인 2차(후속 2) A4 · 2026-12-15)."""
    if keep is None:
        keep = _protected(x, main)
    if not keep:
        for w in words:
            x = x.replace(w, "")
        return x
    at = list(range(len(x))) if at is None else at
    idx = list(range(len(x)))                             # 아직 남은 x 의 글자 자리
    for w in words:
        t = "".join(x[i] for i in idx)
        cut, k = set(), t.find(w)
        while k >= 0:
            if _inside(at[idx[k]], at[idx[k + len(w) - 1]] + 1, keep):
                k = t.find(w, k + 1)                      # 보호 자리 안 — 두고 다음 자리를 본다
                continue
            cut.update(range(k, k + len(w)))
            k = t.find(w, k + len(w))
        if cut:
            idx = [p for n, p in enumerate(idx) if n not in cut]
    return "".join(x[i] for i in idx)


def _drop_season_info(x: str, keep, at) -> str:
    """시즌어를 떼고 정보 탐색어를 뗀다(종전 차례 그대로 — 시즌어 차례대로, 정보 탐색어는 긴 것부터).
    보호 자리 keep 은 받은 열쇠의 자리(at = x 의 글자마다 받은 열쇠 안 자리)로 정해 두고 끝까지 원래 자리째 둔다."""
    return _drop_words(x, [*(w for w, _ in SEASON_WORDS), *sorted(INFO_INTENT_WORDS, key=len, reverse=True)], keep=keep, at=at)


def _strip_at(s: str, main=None) -> list:
    """strip_modifiers 와 똑같이 떼고 남은 글자들의 s(열쇠 꼴) 안 자리 — ''.join(s[p] for p in _strip_at(_kw(k), main)) == strip_modifiers(k, main)."""
    if not main:
        return _strip_kept(s)
    out, off = [], 0
    for seg, kept in _segments(s, main_forms(main)):
        out += [off + p for p in (range(len(seg)) if kept else _strip_kept(seg))]
        off += len(seg)
    return out


# ── 문장에서 열쇠 찾기 (2026-12-15) — 영문 낱말은 통째로 견준다 ──

def _is_az(ch) -> bool:
    return "a" <= ch <= "z"


def key_text(text):
    """문장 → (열쇠 글자열, 글자마다 「바로 앞에 공백이 있었는가」). 글자열은 kw_key(text) 와 같다.
    표시는 영문 낱말의 경계를 볼 때만 쓴다(key_in_text)."""
    nf = _nfkc(str(text or ""))
    gaps, gap = [], True
    for ch in nf:
        if ch.isspace():
            gap = True
            continue
        gaps.extend([gap] + [False] * (len(ch.lower()) - 1))
        gap = False
    return _kw(nf), gaps


def key_in_text(key, kt) -> bool:
    """열쇠(kw_key 꼴)가 문장(key_text 의 결과)에 **낱말로** 들어 있는가.

    글자 겹침으로 찾되, 열쇠의 가장자리가 영문자면 문장에서 그 바로 옆 글자가 **공백 없이 붙은 영문자**일 때는 다른 낱말로 본다
    ('ml' 은 'html' 안에서 · 'ab' 는 'tablet' 안에서 걸리지 않는다). 한글 · 숫자 · 기호 옆과 공백을 사이에 둔 영문자 옆은 종전대로 걸린다
    ('500ml' · 'ab형' · 'ai ml'). 열쇠 **안쪽**의 띄어쓰기는 보지 않는다(종전 그대로 — 탈락어를 띄어 적어도 걸린다).
    한글 열쇠의 글자 겹침('패딩' ← '패딩턴')은 그대로다 — 우리말은 글자만으로 낱말 경계를 알 수 없다."""
    s, gaps = kt
    if not key:
        return False
    if len(gaps) != len(s):
        gaps = [True] * len(s)   # 표시가 글자열과 어긋나면 경계를 모르는 것이다 — 모든 자리를 경계로 둔다(종전처럼 글자 겹침으로 걸린다)
    head, tail = _is_az(key[0]), _is_az(key[-1])
    i = s.find(key)
    while i >= 0:
        j = i + len(key)
        glued_before = head and i > 0 and not gaps[i] and _is_az(s[i - 1])
        glued_after = tail and j < len(s) and not gaps[j] and _is_az(s[j])
        if not glued_before and not glued_after:
            return True
        i = s.find(key, i + 1)
    return False


def _pf(product, key) -> str:
    """상품 정보 한 칸을 **글자 폭을 맞춘 글**로 읽는다 — 상품명 · 스토어 · 분류는 이 함수로만 읽는다(태그는 _tags).

    구분 기호로 나누기 **전에** 폭부터 맞춘다 — '사각/냄비' 와 '사각／냄비'(전각 빗금), '식빵,베이글' 과 '식빵，베이글' 이
    같은 토막으로 나뉘어야 한다(독립 확인 8차 L3 — 나눈 뒤에야 폭을 맞춰 핵심어 하나가 사라졌다)."""
    return _nfkc(str((product or {}).get(key) or ""))


def _leaf(product, fallback=False) -> str:
    """끝 분류 — categoryLeaf(fallback 이면 없을 때 category 경로)를 폭을 맞춘 뒤 '>' 로 다시 나눈 마지막 조각.

    경로를 전각 꺾쇠('＞')로 적으면 끝 분류 칸에 경로가 통째로 들어온다 — 그때도 같은 끝 분류를 본다."""
    path = _pf(product, "categoryLeaf") or (_pf(product, "category") if fallback else "")
    return re.split(r"\s*>\s*", path)[-1].strip() if path else ""


def strip_modifiers(k, main=None) -> str:
    """공백·범용 수식어·숫자+단위('20kg', '10개입')를 떼어 핵심 글자만 남긴다.

    ``main``(메인 키워드)은 **후보**를 뗄 때만 준다 — 후보가 「앞말 + 메인 키워드」 꼴이면(_guarded) 앞말은 앞말대로 떼고 메인 키워드는 그대로 둔다
    ('발효능이버섯' 의 '효능' · '생선물회' 의 '선물' 은 떼지 않는다 — 그 글자는 앞말과 메인 키워드의 것이다). 그 꼴이 아니거나 주지 않으면 종전 그대로다."""
    s = _kw(k)
    if not main:
        return _strip_plain(s)
    return "".join(seg if kept else _strip_plain(seg) for seg, kept in _segments(s, main_forms(main)))


def _lcs_len(a: str, b: str) -> int:
    """최장 공통 부분 문자열 길이."""
    if not a or not b:
        return 0
    best = 0
    prev = [0] * (len(b) + 1)
    for i in range(1, len(a) + 1):
        cur = [0] * (len(b) + 1)
        for j in range(1, len(b) + 1):
            if a[i - 1] == b[j - 1]:
                cur[j] = prev[j - 1] + 1
                if cur[j] > best:
                    best = cur[j]
        prev = cur
    return best


def _tags(product):
    """판매자 태그 — 나누지 않고 통째로 쓴다(쓰는 쪽이 모두 _kw · strip_modifiers 로 폭을 맞춘다)."""
    return [str(t) for t in ((product or {}).get("tags") or []) if isinstance(t, str) and t.strip()]


# ───────────────────────── 상품 쪽 기준 ─────────────────────────

def anchors(product: dict, keyword: str) -> list:
    """글자 겹침을 잴 기준 — 상품명 토큰 · 태그 · 카테고리 끝 분류 · 메인 키워드(수식어 뗀 것)."""
    out = []
    for tok in re.split(_SPLIT_RX, _pf(product, "name")):
        t = strip_modifiers(tok)
        if len(t) >= 2:
            out.append(t)
    for tag in _tags(product):
        t = strip_modifiers(tag)
        if len(t) >= 2:
            out.append(t)
    leaf = _leaf(product)
    if len(_kw(leaf)) >= 2:
        out.append(_kw(leaf))
    k = strip_modifiers(keyword) or _kw(keyword)
    if len(k) >= 2:
        out.append(k)
    return list(dict.fromkeys(out))


def core_anchors(product: dict, keyword: str) -> list:
    """상품의 '핵심 명사' — 메인 키워드와, 상품명 토큰·태그·카테고리 잎이 메인 키워드와 공유하는 글자(2자 이상).
    예) 무뼈닭발 → ['무뼈닭발', '닭발', '무뼈'], 파베초콜릿 → ['파베초콜릿', '초콜릿'], 베이글 → ['베이글'].
    검색광고 API 는 연관어를 수백~수천 개 주므로(코스트코·침대·제주공항·조개구이…) 글자 겹침만으로는 부족하고,
    후보가 이 핵심 명사를 **포함**해야 공략 후보로 본다."""
    k = strip_modifiers(keyword) or _kw(keyword)
    out = [k] if len(k) >= 2 else []
    parts = list(re.split(_SPLIT_RX, _pf(product, "name")))
    parts += _tags(product)
    parts += re.split(r"[/>]", _leaf(product))
    for tok in parts:
        t = strip_modifiers(tok)
        if len(t) < 2 or not k:
            continue
        best = ""
        for i in range(len(t)):
            for j in range(i + 2, len(t) + 1):
                sub = t[i:j]
                if sub in k and len(sub) > len(best):
                    best = sub
        if len(best) >= 2 and best not in out:
            out.append(best)
    return out


def competitor_brand_tokens(names, product: dict, keyword: str = "") -> list:
    """타사 스토어명·브랜드·제조사에서 2자 이상 핵심어를 뽑는다(우리 상품명·스토어·카테고리·태그에 있는 것은 제외).
    '예시네정과' → '예시네' 처럼 꼬리말을 뗀다.

    ⚠️ 참조 구현보다 하나 더 거른다 — 범용 수식어('수제' 등)이거나 우리 핵심 명사 안에 든 말('초콜릿')은
       브랜드로 보지 않는다. 태그가 없을 때 '밀크'라는 브랜드 하나가 '밀크초콜릿'을 지우지 않게 하기 위해서다."""
    own = _kw(_pf(product, "name") + _pf(product, "store") + _pf(product, "category")
              + "".join(_tags(product)))
    cores = core_anchors(product, keyword) if keyword else []
    out = []
    for n in names or []:
        s = _kw(n)
        if not s or s in ("-", "none", "null"):
            continue
        for suf in sorted(_BRAND_SUFFIXES, key=len, reverse=True):
            if s.endswith(suf) and len(s) - len(suf) >= 2:
                s = s[: -len(suf)]
                break
        if len(s) < 2 or s in own or s in out or s in GENERIC_MODIFIERS:
            continue
        if any(s in c for c in cores):
            continue
        out.append(s)
    return out


# ───────────────────────── 개별 판정 ─────────────────────────

def is_noise(candidate) -> bool:
    c = _kw(candidate)
    return any(w in c for w in NOISE_WORDS)


def is_info_intent(candidate, main=None) -> bool:
    """정보를 알아보는 말인가 — 표지는 키워드 열쇠(_kw · 폭 · 공백 · 대소문자를 맞춘 글)에서 글자 겹침으로 찾는다.

    ``main``(메인 키워드)을 주면 「앞말 + 메인 키워드」 꼴 후보에서 메인 키워드 앞 가장자리에 걸친 표지는 세지 않는다(_guarded) —
    능이버섯 상품의 '발효능이버섯'(= '발효 능이버섯')은 '효능' 이 '발효' 와 '능이버섯' 사이에 걸쳐 생긴 것이라 정보 탐색어가 아니다. '능이버섯효능' 은 그대로 정보 탐색어다.
    메인 키워드 안에 통째로 든 표지('유모차이불 세트' 의 '차이')와 「뜻」이 아닌 말 속의 '뜻'('따뜻한 이불')은 세지 않는다(_protected).
    한계 — 메인 키워드를 모르면(main 없음) 낱말 경계를 모른다(글자 겹침 그대로 · '뜻' 예외만 본다). 메인 키워드 뒤에 다른 말이 붙은 후보 · 메인 키워드 아닌 낱말끼리 걸친 것 ·
    메인 키워드 뒤 가장자리에 걸친 것은 종전대로 정보 탐색어로 본다(시험에 적어 둠). 글자로만 찾으므로, 낱말 사이에 걸쳐 우연히 메인 키워드 글자가 생기면
    그 안의 표지도 세지 않는다('…가격차이나…' ← 메인 '차이나' — 시험에 적어 둠)."""
    return has_marker(candidate, INFO_INTENT_WORDS, main)


def relevance_reason(candidate, anc, cores=None, main=None):
    """관련도 사유 — None 이면 관련 있음. ``main`` 을 주면 「앞말 + 메인 키워드」 꼴 후보의 메인 키워드는 그대로 두고 본다(strip_modifiers)."""
    core = strip_modifiers(candidate, main)
    if len(core) < 2:
        return "modifier_only"
    if is_noise(candidate):
        return "noise"
    if cores is not None:
        c = _kw(candidate)
        if not any(x and x.lower() in c for x in cores):
            return "no_core"
    best = max((_lcs_len(core, a) for a in anc), default=0)
    if best >= 2 and (best >= 3 or best / len(core) >= 0.5):
        return None
    return "low_overlap"


def is_relevant(candidate, anc, cores=None, main=None) -> bool:
    """후보에서 범용 수식어를 떼고 남은 글자가 상품명 토큰·태그·카테고리·메인 키워드와 2자 이상 겹쳐야 한다
    (겹침이 3자 이상이거나 남은 글자의 절반 이상). cores 를 주면 후보가 핵심 명사 중 하나를 포함해야 한다."""
    return relevance_reason(candidate, anc, cores, main) is None


def _event_date(rule, year):
    if isinstance(rule, tuple):
        m, d = rule
    else:
        m, d = _VARIABLE_DATES.get(rule, {}).get(year) or _FALLBACK[rule]
    try:
        return date(year, m, d)
    except ValueError:
        return None


def season_word(candidate):
    """후보에 든 시즌어(첫 번째) — 없으면 None."""
    c = _kw(candidate)
    for word, rule in SEASON_WORDS:
        if word in c:
            return word, rule
    return None


def days_until(candidate, today: date):
    """후보 시즌어의 다음 행사까지 남은 날 — 시즌어가 아니면 None."""
    hit = season_word(candidate)
    if not hit:
        return None
    _, rule = hit
    best = None
    for y in (today.year, today.year + 1):
        ev = _event_date(rule, y)
        if ev is None:
            continue
        delta = (ev - today).days
        if delta >= 0 and (best is None or delta < best):
            best = delta
    return best


def season_ok(candidate, today: date) -> bool:
    if not season_word(candidate):
        return True
    delta = days_until(candidate, today)
    return delta is not None and SEASON_MIN_DAYS <= delta <= SEASON_WINDOW_DAYS


def is_competitor_brand(candidate, brand_tokens) -> bool:
    s = _kw(candidate)
    return any(b in s for b in brand_tokens if len(b) >= 2)


def is_other_form(candidate, product: dict, keyword: str = "") -> bool:
    """다른 형태의 상품인가 — 후보가 형태 말(주스·즙·빵 …)로 끝나는데 상품 쪽은 그 형태가 아닐 때.

    상품이 이미 그 형태라는 근거(하나라도 있으면 다른 형태가 아니다)
      ① 상품명·카테고리(끝 분류 포함)·판매자 태그에 그 형태 말이 있다           ('토마토주스' 파는 집)
      ② 같은 형태의 다른 표기가 있다(주스·쥬스 · 케첩·케찹 · 스프·수프)          ('토마토쥬스')
      ③ 한 글자 종류 이름(빵·차·떡) — 상품의 **끝 분류**가 그 종류 이름(사전)과 정확히 같고
         후보가 메인 키워드를 통째로 품었다('베이글빵' ← 끝 분류가 '베이글'). keyword 를 주지 않으면 ③은 보지 않는다.
    """
    c = _kw(candidate)
    ctx = _kw(" ".join([_pf(product, "name"), _pf(product, "category"),
                        _pf(product, "categoryLeaf")] + _tags(product)))
    main = (strip_modifiers(keyword) or _kw(keyword)) if keyword else ""
    # 끝 분류 — categoryLeaf, 없으면 category 경로의 마지막 조각. '식빵/베이글' 은 ['식빵', '베이글'] 로 나눠 본다.
    leaf = _leaf(product, fallback=True)
    leaf_parts = [_kw(x) for x in re.split(r"[/·,]", leaf) if _kw(x)]
    for w in OTHER_FORM_WORDS:
        if not (c.endswith(w) and len(c) > len(w) + (1 if len(w) >= 2 else 2)):
            continue
        if w in ctx or any(a in ctx for a in _FORM_SAME_SPELLING.get(w, ())):
            continue
        kinds = _FORM_KINDS.get(w)
        if kinds and main and main in c[: -len(w)] and any(seg in kinds for seg in leaf_parts):
            continue
        return True
    return False


def _context(product: dict) -> str:
    return _kw(" ".join([_pf(product, "name"), _pf(product, "category"),
                         _pf(product, "categoryLeaf"), _pf(product, "store")] + _tags(product)))


def is_other_variety(candidate, product: dict, keyword: str, cores) -> bool:
    """같은 종류의 다른 상품 — 메인 키워드보다 짧은 핵심 명사('초콜릿')만 공유하고, 그 앞뒤에 붙은 말이
    우리 상품명·태그·카테고리 어디에도 없을 때. 예) 파베초콜릿 상품에 '화이트초콜릿'·'말차생초콜릿',
    무뼈닭발 상품에 '국물닭발'·'튤립닭발'.
    ⛔ 블랙리스트가 아니다 — 붙은 말이 상품 쪽에 있으면 통과한다('생초콜릿'의 '생', 판매자 태그 '다크초콜릿'의 '다크').
       범용 수식어('수제')·시즌어('수능')·정보 탐색어('만들기')는 떼고 본다.
       메인 키워드를 통째로 품은 말('플레인베이글'·'파베초콜릿선물')은 이 판정을 받지 않는다(부록 B 그대로).
       「앞말 + 메인 키워드」 꼴 후보는 메인 키워드를 그대로 두고 본다 — '발효능이버섯' 은 '능이버섯' 을 품은 말이다(붙은 말 검사로 간다)."""
    main = strip_modifiers(keyword) or _kw(keyword)
    c = strip_modifiers(candidate, keyword)
    if not main or not c or main in c:
        return False
    # 「뜻」이 아닌 말 속의 '뜻' 은 두고 뗀다('따뜻한' 이 '따한' 이 되지 않게) — 그 말은 세는 곳(has_marker)과 같이 **받은 열쇠에 그대로 있을 때만** 이다.
    # 꾸밈말 · 시즌어를 떼고 나서 새로 붙은 '따뜻'('따 성탄 뜻한')은 보호하지 않는다(독립 확인 2차(후속 2) A4). 메인 키워드는 위에서 이미 없는 것을 봤다.
    s = _kw(candidate)
    c = _drop_season_info(c, _nm_spans(s), _strip_at(s, keyword))
    hit = max((x for x in (cores or []) if x and x != main and x in c), key=len, default="")
    if not hit:
        return False
    ctx = _context(product)
    i = c.find(hit)
    pieces = [c[:i], c[i + len(hit):]]
    return any(pc and pc not in ctx for pc in pieces)


def _attached_sides(candidate, keyword: str):
    """후보가 메인 키워드를 통째로 품었을 때 그 앞뒤에 붙은 말(수식어·시즌어·정보 탐색어는 뗀 뒤)을
    자리와 함께 돌려준다 — [(붙은 말, 뒤에 붙었는가)]. 품지 않았으면 None.
    「앞말 + 메인 키워드」 꼴 후보(_guarded)는 메인 키워드를 그대로 두고 앞말만 뗀다 — 걸친 글자를 떼면 메인 키워드가 부서져 붙은 말을 볼 수 없다
    ('발효능이버섯' 에서 '효능' 을 떼면 '발이버섯' — 앞에 붙은 '발효' 를 놓친다)."""
    main = strip_modifiers(keyword) or _kw(keyword)
    s = _kw(candidate)
    segs, ats, off = [], [], 0                            # 토막마다 꾸밈말 · 규격을 뗀 글과 남은 글자의 받은 열쇠 안 자리
    for seg, kept in _segments(s, main_forms(keyword)):
        p = list(range(len(seg))) if kept else _strip_kept(seg)
        segs.append(("".join(seg[q] for q in p), kept))
        ats.append([off + q for q in p])
        off += len(seg)
    c = "".join(seg for seg, _ in segs)
    if not main or not c or main not in c or c == main:
        return None
    nm = _nm_spans(s)

    def _clean(x, at):
        # 메인 키워드 안에 통째로 든 시즌어 · 정보 탐색어는 떼지 않는다 — 떼면 메인 키워드가 부서져 붙은 말을 못 본다
        # ('다이어트도시락' 의 '다이어트' · '성탄 다이어트도시락' 의 '성탄' — 독립 확인 1차(후속 2) A3).
        # 메인 키워드 자리는 이 검사가 메인 키워드를 찾는 꼴(꾸밈말 · 규격을 뗀 꼴)에서 정한다(A4) · 「뜻」이 아닌 말 자리는 세는 곳과 같이 받은 열쇠에서 정한다.
        # 둘 다 시즌어 · 정보 탐색어를 떼기 전에 한 번만 정하고 끝까지 원래 자리째 둔다 — 떼고 나서 새로 붙은 말은 보호하지 않는다(독립 확인 2차(후속 2) A4).
        keep = [(at[a], at[b - 1] + 1) for a, b in _main_spans(x, keyword)] + nm
        return _drop_season_info(x, keep, at)

    parts = [seg if kept else _clean(seg, at) for (seg, kept), at in zip(segs, ats)]
    c = "".join(parts)
    i = c.find(main)
    for n, (seg, kept) in enumerate(segs):                # 믿는 자리가 있으면 그 자리에서 가른다(떼고 난 앞말에 새로 생긴 같은 글자를 고르지 않는다)
        if kept and seg == main:
            i = sum(len(x) for x in parts[:n])
            break
    if i < 0:
        return None
    return [(pc, after) for pc, after in ((c[:i], False), (c[i + len(main):], True)) if pc]


#: 메인 키워드가 이런 말로 끝나면 앞에 붙은 면 이름은 「그 면에 쓰는」 도구·그릇이라는 쓰임새다(_front_noodle_is_dish).
#: 먹는 것 이름으로도 끝나는 말은 넣지 않는다('볼' — 믹싱볼과 치즈볼 · 그래서 그릇인 것이 분명한 '믹싱볼'·'샐러드볼'만 둔다).
NONFOOD_HEADS = ("냄비", "그릇", "면기", "솥", "팬", "용기", "접시", "믹싱볼", "샐러드볼", "컵", "젓가락", "포트", "받침", "뚜껑", "집게", "국자",
                 "채반", "제면기", "조리기", "쿠커", "기계", "봉투", "포장지", "스티커", "건조대", "거치대", "보관함", "보관통", "트레이",
                 "타이머", "뜰채")
#: 메인 키워드가 이런 말로 끝나면 앞에 붙은 면 이름은 「그 면에 쓰는」이라는 쓰임새다 — 면에 곁들이는 것('국수육수' · '라면김치').
#: 뜻이 갈리는 말('스프' — 라면스프와 양송이스프는 다른 상품)은 넣지 않는다.
NOODLE_SIDE_HEADS = ("육수", "국물", "장국", "다시", "고명", "토핑", "건더기", "김치", "단무지", "양념", "양념장", "소스")


#: 분류 경로 **어디에든** 이런 말이 있으면 먹는 것이다 — 맨 위 분류가 '식품'이 아니어도 먹는 것은 많다
#: ('출산/육아 > 이유식' · '가공식품 > 밀키트' · '생활/건강 > 반려동물 > 간식' — 독립 확인 4차 L3).
FOOD_CATEGORY_MARKS = ("식품", "음식", "먹거리", "간식", "음료", "이유식", "분유", "간편식", "밀키트", "반찬", "과자", "농산물", "수산물",
                       "축산물", "김치", "면류", "사료")
#: 분류 경로에 이런 것이 **함께** 있으면 먹는 것 표지를 믿지 않는다 — '주방용품 > 식품보관용기' · '가전 > 김치냉장고'는 먹는 것이 아니다.
#: ⚠️ 이 표지들은 「먹는 것이 아니다」를 **확정하지 않는다**(독립 확인 5차 L3). 종전에는 맨 위가 '스포츠/레저'면 먹는 것이 아니라고 확정해
#:    '스포츠/레저 > 캠핑 > 비상식량'의 '우동비상식량'이 통과했다 — 어느 대분류에든 먹는 것은 있고, 그 이름을 다 적어 둘 수 없다.
NONFOOD_TOP_CATEGORIES = ("패션의류", "패션잡화", "화장품/미용", "디지털/가전", "가구/인테리어", "스포츠/레저", "도서")
#: '용품'·'조리'처럼 넓은 말은 넣지 않는다('유아용품 > 유아식' · '간편조리식품'처럼 먹는 것을 품는 분류가 있다).
NONFOOD_CATEGORY_MARKS = ("주방", "조리도구", "조리기구", "식기", "그릇", "냄비", "수납", "욕실", "청소", "세탁", "문구", "공구", "가전", "가구", "인테리어",
                          "완구", "의류", "잡화", "침구")


def _is_food(product: dict):
    """상품이 먹는 것으로 **확인되는가** — True 또는 None(확인 못 함). 「먹는 것이 아니다」는 분류로 정하지 않는다.

    · 분류 경로에 먹는 것 표지(FOOD_CATEGORY_MARKS)만 있으면 True.
    · 분류가 없거나 · 먹는 것 표지가 없거나 · 도구 쪽 표지와 겹치면('주방용품 > 식품보관용기' · '가전 > 김치냉장고') None.
    분류는 판정을 **더 엄격하게만** 만든다 — 먹는 것으로 확인되면 메인 키워드가 도구 말로 끝나도 통과시키지 않는다.
    통과는 분류가 아니라 메인 키워드의 말(_front_noodle_is_dish)로만 정한다.
    """
    cat = re.sub(r"\s+", "", _pf(product, "category"))
    parts = [p for p in cat.split(">") if p]
    if not parts:
        return None
    food = any(m in cat for m in FOOD_CATEGORY_MARKS)
    tool = parts[0] in NONFOOD_TOP_CATEGORIES or any(m in cat for m in NONFOOD_CATEGORY_MARKS)
    return True if food and not tool else None


#: 도구·그릇 말 바로 앞에 오면 「분량」을 세는 말이다 — '곰탕한그릇' · '떡볶이2컵' · '모둠회한접시'는 먹는 것이다(그릇이 아니다).
#: 숫자는 한두 자리만 분량으로 본다('2컵' · '0.5컵' · '1/2컵') — 세 자리 넘는 숫자는 재질·규격 번호다('스텐 304 냄비').
#: 길이·부피 단위가 붙은 치수('20cm 냄비' · '500ml 컵')는 그릇의 크기라 분량이 아니고, 무게('300g 컵')와 '인분'은 담긴 것의 양이라 분량이다.
#: 글자 폭이 다른 숫자('２')는 보기 전에 한 가지로 바꾼다(_nfkc) — 꾸밈말 떼기(_UNIT_RX)는 두 숫자를 똑같이 떼므로 여기서도 똑같이 읽어야 한다.
#: 한계 — 이 목록 밖의 세는 말('열 그릇' · '스무 컵')은 분량으로 읽지 못한다. 그때도 분류가 먹는 것으로 확인되면 통과하지 않는다(_is_food).
_SERVING_COUNT_RX = re.compile(r"(?:[한두세네몇반]|다섯|여섯|일곱|여덟|아홉|여러|두어|서너|너덧|너댓|(?<![0-9])[0-9]{1,2}|[0-9](?:kg|g)|인분)$")


def _ends_with_tool(base: str) -> bool:
    """메인 키워드가 도구·그릇 말(NONFOOD_HEADS)로 끝나는가 — 그 말 앞이 분량을 세는 말이면 아니다('국밥한그릇').

    세는 말처럼 보이기만 해도 도구로 보지 않는다('만두그릇'의 '두') — 통과시키지 않는 쪽이 안전하다."""
    base = _nfkc(base)
    for head in NONFOOD_HEADS:
        if base.endswith(head):
            stem = base[:-len(head)]
            if not (stem and _SERVING_COUNT_RX.search(stem)):
                return True
    return False


def _serving_before_tool(word: str) -> bool:
    """도구·그릇 말 **바로 앞**에 분량을 세는 말이 있는가 — 낱말 어디에 있든 본다('떡볶이2컵세트' · '국밥한그릇포장').

    꾸밈말을 떼기 전 키워드에 쓴다 — 숫자는 꾸밈말로 떨어져 나가 메인 키워드에는 남지 않는다('떡볶이 2컵' → '떡볶이컵').
    도구 말 **뒤**에 붙은 치수·개수('스텐 냄비 20cm' · '냄비 2개')는 분량이 아니다(독립 확인 6차 L3 — 끝이 도구 말인지만 보다가 치수를 뒤에 쓴 냄비를 놓쳤다)."""
    word = _nfkc(word)
    for head in NONFOOD_HEADS:
        i = word.find(head)
        while i >= 0:
            if i and _SERVING_COUNT_RX.search(word[:i]):
                return True
            i = word.find(head, i + 1)
    return False


def _front_noodle_is_dish(product: dict, main: str, raw: str = "") -> bool:
    """메인 키워드 **앞에** 붙은 면 이름이 품목을 바꾸는가 — 기본은 「바꾼다」이고, 통과시키는 꼴은 둘뿐이다(정해진 말 목록).

    · 메인 키워드가 면에 곁들이는 것(NOODLE_SIDE_HEADS)으로 끝난다 — '국수육수'는 육수다.
    · 메인 키워드가 도구·그릇 말(NONFOOD_HEADS · '○○세트' 포함)로 끝나고, 상품이 먹는 것으로 확인되지 않았다 —
      '라면냄비'·'국수그릇'은 그 냄비·그릇 그대로다.
    그 밖은 모두 다른 상품이다 — '우동밀키트'·'라면떡볶이'·'우동비상식량'. 분류가 무엇이든(주방용품 · 스포츠/레저 …) 같다.
    모르면 넣지 않는 쪽이 안전하다(엉뚱한 상품의 말을 권하는 것이 권할 말 하나를 빼는 것보다 나쁘다).
    대가 — 목록에 없는 도구 말로 끝나는 상품은 '라면○○' 같은 말 하나가 빠진다.
    한계 — 도구 말로 끝나는 먹는 것 이름('○○한그릇'은 세는 말로 가린다)이 더 있어도, 분류가 먹는 것으로 확인되지 않으면 통과한다.
    """
    if main.endswith(NOODLE_SIDE_HEADS):
        return False
    if _is_food(product):
        return True
    # 꾸밈말을 뗀 말(main)이 도구 말로 끝나야 하고, 떼기 전 말(raw)의 도구 말 앞에 분량을 세는 말이 없어야 한다 —
    # 숫자는 꾸밈말로 떨어져 나가므로('떡볶이2컵' → '떡볶이컵') 분량은 떼기 전 말에서 본다. 글자 폭이 다른 숫자도 같게 읽는다('２컵').
    base = main[:-2] if main.endswith("세트") and len(main) > 2 else main
    if not _ends_with_tool(base):
        return True
    return _serving_before_tool(_kw(raw))


def _noodle_word(piece: str, after: bool, front_is_dish: bool = False) -> str:
    """붙은 말이 면 요리를 뜻하는가 — 맞은 말을 돌려준다(아니면 '').

    우리말 합친 말은 뒤에 오는 말이 그 물건이다('곰탕라면'은 라면 · '라면냄비'는 냄비).
    · '라면'·'국수'·'우동'·'칼국수'·'컵라면' — **뒤에 붙으면** 늘 면이다('곰탕라면' · '쌀국수').
      **앞에 붙으면** 쓰임새가 분명할 때(도구·그릇 · 면에 곁들이는 것 — '라면냄비' · '국수그릇' · '국수육수')만 빼고 품목을 바꾼다
      (``front_is_dish`` — '우동밀키트' · '라면떡볶이').
    · '사리' — 그 말 자체이거나 '○면사리'·'사리면'일 때만('사리곰탕' · '라면사리'). 앞뒤 어느 쪽이든 본다. '고사리'는 나물이다.
    · '면' — **뒤에 붙은** 한 글자일 때만('곰탕면'). 앞에 붙은 '면'은 소재다('면수건' · '면행주').
    """
    if piece == "사리" or piece.endswith("면사리") or piece == "사리면":
        return "사리"
    if not after and not front_is_dish:
        return ""
    for w in NOODLE_WORDS:
        if w in piece:
            return w
    if piece == "면" and after:
        return "면"
    return ""


def _word_hit(piece: str, words) -> str:
    """붙은 말이 사전의 말인가 — 두 글자 이상은 포함, 한 글자는 정확히 같을 때만. 맞은 말을 돌려준다(없으면 '')."""
    for w in sorted(words, key=len, reverse=True):
        if (len(w) >= 2 and w in piece) or piece == w:
            return w
    return ""


def _meat_kind_of_piece(piece: str) -> str:
    for kind, words in MEAT_KINDS:
        if _word_hit(piece, words):
            return kind
    return ""


def _meat_kinds_of_product(ctx: str, main: str) -> set:
    """상품 쪽에 적힌 주재료 — 두 글자 이상은 글자 포함, 한 글자('닭'·'소')는 메인 키워드 바로 앞에 붙어 있을 때만('닭곰탕')."""
    out = set()
    for kind, words in MEAT_KINDS:
        for w in words:
            if (len(w) >= 2 and w in ctx) or (len(w) == 1 and main and (w + main) in ctx):
                out.add(kind)
                break
    return out


def other_item_with_main(candidate, product: dict, keyword: str):
    """메인 키워드를 통째로 품은 말인데도 다른 상품인가 — 사유 코드(other_variety · other_form) 또는 None.

    ① 주재료(고기)가 상품 쪽과 다르다 → other_variety   ('닭곰탕' ← 한우곰탕 · 상품 쪽 주재료를 알 때만)
    ② 먹는 대상이 다르다           → other_variety   ('아이곰탕' · '강아지육포' ← 상품 쪽에 그 대상이 없음)
    ③ 면·라면 이름이다             → other_form      ('사리곰탕' · '곰탕라면' ← 상품 쪽에 면이 없음)
       면 이름이 **앞에** 붙은 말도 다른 상품이다('우동밀키트' ← 스테이크 밀키트).
       도구·그릇 · 면에 곁들이는 것 앞이면 쓰임새라 통과한다('라면냄비' · '국수그릇' · '국수육수') — _front_noodle_is_dish.
    """
    pieces = _attached_sides(candidate, keyword)
    if not pieces:
        return None
    main = strip_modifiers(keyword) or _kw(keyword)
    ctx = _context(product)
    own_kinds = _meat_kinds_of_product(ctx, main)
    front_is_dish = _front_noodle_is_dish(product, main, keyword)
    for pc, after in pieces:
        if pc in ctx:
            continue   # 붙은 말이 상품 쪽에 그대로 있다 — 같은 상품을 부르는 말
        kind = _meat_kind_of_piece(pc)
        if kind and own_kinds and kind not in own_kinds:
            return "other_variety"
        grp = next((g for g in AUDIENCE_GROUPS
                    if any(pc == w or pc == w + "용" or (len(w) >= 3 and w in pc) for w in g)), None)
        if grp and not any(w in ctx for w in grp):
            return "other_variety"
        noodle = _noodle_word(pc, after, front_is_dish)
        if noodle and noodle not in ctx and noodle not in main:
            return "other_form"
    return None


def name_worthy(candidate, main=None) -> bool:
    """「상품명에 넣을 말」로 처방해도 되는가 — 시즌어는 며칠 뒤 지나가므로 상품명에는 넣지 않는다(광고·공략 키워드로는 쓴다).
    ``main``(메인 키워드)은 공략 키워드를 고른 쪽과 같은 것을 준다 — 정보 탐색어를 같은 눈으로 본다(is_info_intent)."""
    return season_word(candidate) is None and not is_info_intent(candidate, main)


# ───────────────────────── 한 상품의 판정기 ─────────────────────────

class Gate:
    """한 상품·한 생성일에 대한 판정기. 후보마다 ``reason(kw)`` — None 이면 통과(정보 탐색어 여부는 따로)."""

    def __init__(self, product: dict, keyword: str, today=None, competitor_names=None):
        # 상품 정보는 들어올 때 한 번 폭을 맞춘다(_pf) — 아래 함수들도 저마다 _pf 로 읽으므로 따로 불러도 같다.
        self.product = {
            "name": _pf(product, "name"),
            "category": _pf(product, "category"),
            "categoryLeaf": _pf(product, "categoryLeaf"),
            "tags": _tags(product),
            "store": _pf(product, "store"),
        }
        self.keyword = keyword or ""
        self.main_ns = _kw(keyword)
        if isinstance(today, datetime):
            today = today.date()
        self.today = today or date.today()
        self.anchors = anchors(self.product, self.keyword)
        self.cores = core_anchors(self.product, self.keyword)
        self.brands = competitor_brand_tokens(competitor_names, self.product, self.keyword)

    def reason(self, kw):
        r = relevance_reason(kw, self.anchors, self.cores, self.keyword)
        if r:
            return r
        if not season_ok(kw, self.today):
            return "season_passed"
        if is_competitor_brand(kw, self.brands):
            return "competitor_brand"
        if is_other_form(kw, self.product, self.keyword):
            return "other_form"
        if is_other_variety(kw, self.product, self.keyword, self.cores):
            return "other_variety"
        return other_item_with_main(kw, self.product, self.keyword)

    def ok(self, kw) -> bool:
        return self.reason(kw) is None

    def is_main(self, kw) -> bool:
        """메인 키워드 자신인가 — 폭 · 공백 · 대소문자만 다른 것도 같은 말이다. 「메인 키워드와 같다」는 대조는 여기 한 곳에서만 한다."""
        return bool(kw) and kw_key(kw) == self.main_ns

    def split(self, rows, key="keyword"):
        """행 목록 → (통과 행, 탈락 행[사유 붙임]). 메인 키워드 자신은 어느 쪽에도 넣지 않는다.
        통과 행 중 정보 탐색어에는 ``infoIntent: True`` 를 붙인다(공략에서만 빠진다)."""
        passed, excluded = [], []
        for r in rows or []:
            kw = r.get(key) if isinstance(r, dict) else r
            if not kw or self.is_main(kw):
                continue
            row = dict(r) if isinstance(r, dict) else {key: kw}
            why = self.reason(kw)
            if why:
                row["reason"] = why
                excluded.append(row)
            else:
                if is_info_intent(kw, self.keyword):
                    row["infoIntent"] = True
                passed.append(row)
        return passed, excluded

    def describe(self):
        """묶음에 저장할 판정 정보(영업자 확인용)."""
        return {"version": GATE_VERSION, "date": self.today.isoformat(), "cores": self.cores[:6],
                "brandTokens": len(self.brands), "hasTags": bool(self.product["tags"])}
