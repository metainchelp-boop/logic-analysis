/* ===== 로직 분석 — API 헬퍼 & 유틸리티 ===== */

// ===== 앱 버전 (한 곳에서 관리) =====
var APP_VERSION = window.APP_VERSION = 'v7.0.0';

// ===== 401 중복 새로고침 방지 플래그 =====
var _isAuthRedirecting = false;

// ===== 토스트 알림 시스템 =====
var toast = (function() {
    var container = null;
    function _getContainer() {
        if (container) return container;
        container = document.createElement('div');
        container.id = 'toast-container';
        container.style.cssText = 'position:fixed;top:20px;right:20px;z-index:99999;display:flex;flex-direction:column;gap:8px;pointer-events:none;';
        document.body.appendChild(container);
        return container;
    }
    function show(message, type) {
        var colors = {
            error: { bg: '#FEE2E2', border: '#EF4444', text: '#991B1B', icon: '\u274C' },
            success: { bg: '#DCFCE7', border: '#22C55E', text: '#166534', icon: '\u2705' },
            warn: { bg: '#FEF9C3', border: '#EAB308', text: '#854D0E', icon: '\u26A0\uFE0F' },
            info: { bg: '#DBEAFE', border: '#3B82F6', text: '#1E40AF', icon: '\u2139\uFE0F' }
        };
        var c = colors[type] || colors.info;
        var el = document.createElement('div');
        el.style.cssText = 'background:' + c.bg + ';border:1px solid ' + c.border + ';color:' + c.text + ';padding:12px 18px;border-radius:10px;font-size:13px;font-weight:500;box-shadow:0 4px 12px rgba(0,0,0,0.12);pointer-events:auto;max-width:380px;opacity:0;transform:translateX(40px);transition:all 0.3s ease;';
        el.textContent = c.icon + '  ' + message;
        _getContainer().appendChild(el);
        requestAnimationFrame(function() { el.style.opacity = '1'; el.style.transform = 'translateX(0)'; });
        setTimeout(function() {
            el.style.opacity = '0'; el.style.transform = 'translateX(40px)';
            setTimeout(function() { if (el.parentNode) el.parentNode.removeChild(el); }, 300);
        }, type === 'error' ? 5000 : 3000);
    }
    return {
        error: function(msg) { show(msg, 'error'); },
        success: function(msg) { show(msg, 'success'); },
        warn: function(msg) { show(msg, 'warn'); },
        info: function(msg) { show(msg, 'info'); }
    };
})();

// API 헬퍼 (인증 토큰 자동 포함 + 에러 토스트)
var API_BASE = '/api';
function _authHeaders(extra) {
    var headers = {};
    try {
        var token = sessionStorage.getItem('logic_token');
        if (token) headers['Authorization'] = 'Bearer ' + token;
    } catch(e) {}
    if (extra) { for (var k in extra) headers[k] = extra[k]; }
    return headers;
}
// quiet — 이 요청의 실패 알림은 부른 화면이 직접 띄운다(서버가 준 이유를 한 번만 · 2026-11-29). 403 · 5xx · 연결 오류의 공통 알림을 끈다.
//         세션 만료(401 → 다시 로그인) 알림은 화면이 곧 다시 열리므로 그대로 띄우고, 응답에 notified 를 붙여 화면이 겹쳐 띄우지 않게 한다.
function _handleResponse(r, quiet) {
    if (!r.ok) {
        var status = r.status;
        if (status === 401) {
            // 세션 만료로 리로드하는 조건:
            // 1) 로그인 API가 아닐 것 (로그인 실패 401은 정상)
            // 2) 현재 토큰이 있을 것 (비로그인 상태면 리로드 불필요)
            // 3) 아직 리다이렉트 중이 아닐 것 (중복 방지)
            var isLoginRequest = r.url && r.url.indexOf('/auth/login') !== -1;
            // 이미 다시 로그인으로 가는 중이면(앞 401 이 토큰을 지움) 뒤이어 온 quiet 요청의 401 도 「이미 알림」으로 —
            // 토큰이 없어진 뒤라 일반 응답으로 돌아와 화면이 알림을 하나 더 띄웠다(교차검증 반영 2026-11-29). quiet 없는 호출은 종전 그대로.
            if (quiet && !isLoginRequest && _isAuthRedirecting) {
                return Promise.resolve({ success: false, detail: '인증 만료', notified: true });
            }
            var hasToken = false;
            try { hasToken = !!sessionStorage.getItem('logic_token'); } catch(e) {}
            if (!isLoginRequest && hasToken && !_isAuthRedirecting) {
                _isAuthRedirecting = true;
                toast.error('인증이 만료되었습니다. 다시 로그인해주세요.');
                try { sessionStorage.removeItem('logic_token'); sessionStorage.removeItem('logic_user'); } catch(e) {}
                setTimeout(function() { location.reload(); }, 1500);
                return Promise.resolve({ success: false, detail: '인증 만료', notified: true });
            }
        } else if (status === 403) {
            if (!quiet) toast.error('접근 권한이 없습니다.');
        } else if (status >= 500) {
            if (!quiet) toast.error('서버 오류가 발생했습니다. (' + status + ')');
        }
        return r.json().catch(function() { return { success: false, detail: '요청 실패 (' + status + ')' }; })
            .then(function(body) {
                if (body && typeof body === 'object' && !body.hasOwnProperty('success')) {
                    body.success = false;
                }
                // ⚠️ FastAPI 422(요청 형식 오류)는 detail 이 **객체 배열**이라, 화면들이
                //    toast.error(res.detail) 하면 「[object Object]」만 뜬다(2026-08-05 신고).
                //    detail 을 여기서 한 번만 사람이 읽을 문장으로 바꿔 전 화면을 함께 고친다.
                if (body && typeof body === 'object' && body.detail && typeof body.detail !== 'string') {
                    body.detailRaw = body.detail;   // 원문 보존(진단용)
                    var d = body.detail;
                    try {
                        if (Array.isArray(d)) {
                            body.detail = d.map(function(x) {
                                var where = Array.isArray(x && x.loc) ? x.loc.filter(function(v) {
                                    return v !== 'body';
                                }).join('.') : '';
                                var msg = (x && (x.msg || x.message)) || '형식 오류';
                                return where ? (where + ': ' + msg) : msg;
                            }).join(' · ');
                        } else {
                            body.detail = (d && (d.msg || d.message)) || JSON.stringify(d);
                        }
                    } catch (e) { body.detail = '요청 형식 오류 (' + status + ')'; }
                }
                return body;
            });
    }
    return r.json().then(function(body) {
        if (body && typeof body === 'object' && !body.hasOwnProperty('success')) {
            body.success = true;
        }
        return body;
    });
}
function _handleNetworkError(e, quiet) {
    if (!quiet) toast.error('네트워크 연결 오류 — 인터넷 연결을 확인해주세요.');
    throw e;
}
var api = {
    get: function(url, opts) {
        var q = !!(opts && opts.quiet);
        return fetch(API_BASE + url, { headers: _authHeaders() })
            .then(function(r) { return _handleResponse(r, q); }).catch(function(e) { return _handleNetworkError(e, q); });
    },
    post: function(url, body) {
        return fetch(API_BASE + url, {
            method: 'POST',
            headers: _authHeaders({ 'Content-Type': 'application/json' }),
            body: JSON.stringify(body),
        }).then(_handleResponse).catch(_handleNetworkError);
    },
    put: function(url, body) {
        return fetch(API_BASE + url, {
            method: 'PUT',
            headers: _authHeaders({ 'Content-Type': 'application/json' }),
            body: JSON.stringify(body),
        }).then(_handleResponse).catch(_handleNetworkError);
    },
    del: function(url, opts) {
        var q = !!(opts && opts.quiet);
        return fetch(API_BASE + url, { method: 'DELETE', headers: _authHeaders() })
            .then(function(r) { return _handleResponse(r, q); }).catch(function(e) { return _handleNetworkError(e, q); });
    },
    patch: function(url, body) {
        return fetch(API_BASE + url, {
            method: 'PATCH',
            headers: _authHeaders({ 'Content-Type': 'application/json' }),
            body: JSON.stringify(body),
        }).then(_handleResponse).catch(_handleNetworkError);
    },
};

/* 업체명 비교용 정규화 — 서버 `client_dashboard.lookup_norm` 과 **같은 규칙**이어야 한다.
   ⚠️ 왜 필요한가(2026-09-14 신고 #265) — 업체 검색이 글자 그대로 비교라
      **띄어쓰기 하나만 달라도 0건**이었다. 실측: 활성 업체 787곳 중 **234곳(30%)**이
      이름에 공백·기호를 갖고 있다. 「메타 아이앤씨」를 「메타아이앤씨」로 치면 못 찾는다.
   ⚠️ 저장된 이름은 건드리지 않는다 — **비교할 때만** 정규화한다(표시는 원문 그대로).
   ⚠️ 서버 규칙을 바꾸면 여기도 함께 바꿀 것. 한쪽만 고치면 「검색은 되는데 서버는 모른다」가 된다. */
/* 오래된 순위 배지(2026-09-28 대표 지시) — 「며칠 전 값」인지 보여 준다.
   ⚠️ 오래됐는지는 **서버가 정한다**(backend/rank_staleness.py · 오늘·어제=최신, 2일 전부터 오래됨).
      화면은 서버가 준 stale·stale_days 를 그리기만 한다 — 규칙을 여기서 다시 계산하지 않는다.
   왜: 2페이지(41위 아래)를 수집기가 확인하지 못하면, 1페이지에서 못 찾은 상품은 마지막 순위가 그대로 남는다.
       그 값을 오늘 값처럼 보여 주면 안 된다. */
window.rankStaleChip = function rankStaleChip(stale, days, at) {
    if (!stale || days === null || days === undefined) return null;
    var md = String(at || '').slice(5, 10).replace('-', '/');
    return React.createElement('span', {
        style: { marginLeft: 6, fontSize: 10.5, fontWeight: 800, padding: '1px 7px', borderRadius: 999,
                 background: '#fffbeb', color: '#b45309', border: '1px solid #fde68a', whiteSpace: 'nowrap',
                 verticalAlign: 'middle', display: 'inline-block' },
        title: '마지막 확인 ' + (at || '') + ' — 그 뒤로는 1페이지(40위 안)에서 찾지 못해 순위를 새로 확인하지 못했습니다. ' +
               '수집기가 2페이지(41위 아래)를 확인하지 못하는 동안에는 마지막으로 확인한 순위가 그대로 남습니다.'
    }, (md ? md + ' 값 · ' : '') + days + '일 전');
};

window.lookupNorm = function lookupNorm(x) {
    return String(x == null ? '' : x).replace(/[\s\-_.,()\[\]/·&+'"]/g, '').toLowerCase();
};

// 숫자 포맷팅
function fmt(n) {
    return n != null ? Number(n).toLocaleString() : '-';
}

// 리뷰 실측 앵커 — '자사 상품' 월판매·월매출 단일 계산(모든 섹션 공통).
//   판매량 추정 배너·시장 규모 보정이 같은 값을 쓰도록 여기서 한 번만 계산한다.
//   가정: 식품 평균 리뷰 작성률 11.6% · 운영 12개월. (rc/rate=누적판매, ÷12=월판매)
window.REVIEW_WRITE_RATE = 0.116;
window.reviewAnchorEstimate = function reviewAnchorEstimate(reviewCount, price) {
    var rc = Number(reviewCount) || 0;
    if (rc <= 0) return null;
    var rate = window.REVIEW_WRITE_RATE;
    var cumSales = Math.round(rc / rate);
    var monthlyUnits = Math.round(cumSales / 12);
    var p = Number(price) || 0;
    return {
        reviewCount: rc,
        cumSales: cumSales,
        monthlyUnits: monthlyUnits,
        monthlyRevenue: p > 0 ? monthlyUnits * p : null,
    };
};

// 경쟁강도 라벨
function compLabel(c) {
    var map = { '낮음': '낮음', 'LOW': '낮음', '보통': '보통', 'MEDIUM': '보통', '높음': '높음', 'HIGH': '높음', '': '-' };
    return map[c] || c || '-';
}

// 경쟁강도 배지 클래스
function compClass(c) {
    var low = ['낮음', 'LOW', ''];
    var mid = ['보통', 'MEDIUM'];
    if (low.indexOf(c) !== -1) return 'badge-green';
    if (mid.indexOf(c) !== -1) return 'badge-amber';
    return 'badge-red';
}

// ===== 공통 유틸리티 (리팩토링 v3.9.11) =====

// 순위 뱃지 (1~3위 금/은/동)
function getRankBadge(rank) {
    if (rank <= 3) {
        var cls = rank === 1 ? 'gold' : rank === 2 ? 'silver' : 'bronze';
        return React.createElement('span', { className: 'rank-badge ' + cls }, rank);
    }
    return rank;
}

// SEO 점수 색상
function scoreColor(s) {
    return s >= 70 ? '#059669' : s >= 40 ? '#d97706' : '#dc2626';
}

// SEO 점수 배경색
function scoreBg(s) {
    return s >= 70 ? '#ecfdf5' : s >= 40 ? '#fffbeb' : '#fef2f2';
}

// 순위별 CTR 테이블 (1~80위, 업계 벤치마크)
var CTR_TABLE = [
    0.080,0.070,0.060,0.050,0.030,0.025,0.020,0.018,0.016,0.015,
    0.013,0.012,0.011,0.010,0.010,0.009,0.009,0.008,0.008,0.008,
    0.007,0.007,0.006,0.006,0.006,0.005,0.005,0.005,0.005,0.005,
    0.004,0.004,0.004,0.004,0.004,0.003,0.003,0.003,0.003,0.003,
    0.0028,0.0026,0.0024,0.0022,0.0020,0.0019,0.0018,0.0017,0.0016,0.0015,
    0.0014,0.0013,0.0013,0.0012,0.0012,0.0011,0.0011,0.0010,0.0010,0.0010,
    0.0010,0.0010,0.0010,0.0010,0.0010,0.0010,0.0010,0.0010,0.0010,0.0010,
    0.0010,0.0010,0.0010,0.0010,0.0010,0.0010,0.0010,0.0010,0.0010,0.0010
];

// CTR 가져오기 (rank: 1-based)
function getCTR(rank) {
    return rank >= 1 && rank <= CTR_TABLE.length ? CTR_TABLE[rank - 1] : 0.001;
}

// 붙여넣은 상품 페이지 HTML에서 상품 URL 자동 추출 (URL 따로 입력 불필요)
// 우선순위: og:url 메타 → canonical → HTML 내 네이버 쇼핑 상품 URL 패턴
// 지원 호스트: smartstore / brand(브랜드스토어) / shopping(가격비교) + m. 서브도메인
var _naverProductUrlRe = /https?:\/\/(?:[a-z0-9-]+\.)*(?:smartstore|brand|shopping)\.naver\.com(?:\/[A-Za-z0-9_-]+)?\/(?:products|catalog)\/\d+/g;
// og:url/canonical 검증용 — 가격비교(search.shopping.naver.com/catalog/123)처럼
// 도메인 바로 뒤에 catalog/products가 오는 경우까지 허용 (중간 경로 0개 이상)
var _naverProductUrlTest = /naver\.com\/(?:[\w-]+\/)*(?:products|catalog)\/\d+/;
// 2026-09-23 대표 결정 A(③) — 붙여넣는 HTML 에는 og:url·canonical 이 없다(저장본 751건 중 0건) →
// 검색엔진용 상품 정보(JSON-LD · 746건)의 상품 번호 + **진짜 스토어 이름**으로 본 상품 주소를 만든다.
// ⚠️ JSON-LD 안의 주소는 스토어 이름 대신 main 이 든 범용 주소라 쓰지 않는다(광고주 분석이 주소의 스토어
//    이름으로 보조 대조를 해 'main' 이면 엉뚱한 상품과 맞춘다). main·inflow 같은 공용 경로 주소는 어느 경로로도 안 돌려준다.
// ⚠️ 서버 backend/detail_ld.py(product_url_with_reason) · 맞춤제안서 public/proposal 과 같은 규칙.
var _PRODUCT_NOT_SLUG = { main: 1, inflow: 1, i: 1, category: 1, products: 1, search: 1, profile: 1, v2: 1, api: 1 };
function _ldProductNo(h) {
    var re = /<script[^>]+type=["']application\/ld\+json["'][^>]*>([\s\S]*?)<\/script>/gi, m;
    while ((m = re.exec(h))) {
        try {
            var d = JSON.parse(m[1].trim()), items = Array.isArray(d) ? d : [d];
            if (d && !Array.isArray(d) && Array.isArray(d['@graph'])) items = items.concat(d['@graph']);
            for (var i = 0; i < items.length; i++) {
                var it = items[i];
                if (it && typeof it === 'object' && String(it['@type'] || '') === 'Product') {
                    var ids = [it.productID, it.sku];
                    for (var j = 0; j < ids.length; j++) { var v = String(ids[j] == null ? '' : ids[j]).trim(); if (/^\d{4,}$/.test(v)) return v; }
                    return '';
                }
            }
        } catch (e) { /* 깨진 블록은 건너뛴다 */ }
    }
    return '';
}
function _productUrlFromLd(h) {
    var no = _ldProductNo(h); if (!no) return '';
    var re = /https?:\/\/(?:m\.)?(smartstore|brand)\.naver\.com\/([A-Za-z0-9_-]+)\/products\/(\d+)/g, m;
    while ((m = re.exec(h))) { if (m[3] === no && !_PRODUCT_NOT_SLUG[m[2]]) return 'https://' + m[1] + '.naver.com/' + m[2] + '/products/' + no; }
    var sre = /(?:https?:)?\/\/(?:m\.)?(smartstore|brand)\.naver\.com\/([A-Za-z0-9_-]+)/g, seen = {}, keys = [];
    while ((m = sre.exec(h))) { if (_PRODUCT_NOT_SLUG[m[2]]) continue; var k = m[1] + '|' + m[2]; if (!seen[k]) { seen[k] = 1; keys.push(k); } }
    if (keys.length === 1) { var p = keys[0].split('|'); return 'https://' + p[0] + '.naver.com/' + p[1] + '/products/' + no; }
    return '';   // 스토어가 여러 종류면 남의 스토어를 잡지 않도록 비운다
}
function _isGenericStoreUrl(u) { var m = /naver\.com\/([A-Za-z0-9_-]+)\/products\//.exec(u || ''); return !!(m && _PRODUCT_NOT_SLUG[m[1]]); }
function extractProductUrlFromHtml(html) {
    if (!html || typeof html !== 'string') return '';
    try {
        // JSON(window 상태 등) 안의 URL은 슬래시가 "\/" 로 이스케이프돼 있어
        // 정규식이 못 잡는다 → 사본에서 슬래시를 복원해 함께 검사한다.
        var h = html.indexOf('\\/') >= 0 ? html.replace(/\\\//g, '/') : html;
        var m;
        m = h.match(/<meta[^>]+property=["']og:url["'][^>]*content=["']([^"']+)["']/i)
            || h.match(/<meta[^>]+content=["']([^"']+)["'][^>]*property=["']og:url["']/i);
        if (m && m[1] && _naverProductUrlTest.test(m[1]) && !_isGenericStoreUrl(m[1])) return m[1].split('?')[0];
        m = h.match(/<link[^>]+rel=["']canonical["'][^>]*href=["']([^"']+)["']/i)
            || h.match(/<link[^>]+href=["']([^"']+)["'][^>]*rel=["']canonical["']/i);
        if (m && m[1] && _naverProductUrlTest.test(m[1]) && !_isGenericStoreUrl(m[1])) return m[1].split('?')[0];
        // 3) 검색엔진용 상품 정보(JSON-LD)의 상품 번호 + 진짜 스토어 이름 (2026-09-23)
        var ld = _productUrlFromLd(h);
        if (ld) return ld;
        // 4) HTML 내 네이버 쇼핑 상품 URL 중 '가장 많이 등장하는 것' = 본 상품
        //    (추천/광고 상품은 보통 1번만 나옴 → 빈도로 본 상품 구별, 2회 이상만 신뢰)
        //    smartstore 외에 brand(브랜드스토어)·shopping(가격비교)·m. 모바일도 인식
        var all = h.match(_naverProductUrlRe);
        if (all && all.length) {
            var counts = {};
            for (var i = 0; i < all.length; i++) { var u = all[i].split('?')[0]; if (_isGenericStoreUrl(u)) continue; counts[u] = (counts[u] || 0) + 1; }
            var best = '', bestN = 0;
            for (var k in counts) { if (counts[k] > bestN) { bestN = counts[k]; best = k; } }
            if (best && bestN >= 2) return best;
            // 2회 미만이라도 후보 상품 URL이 '단 하나'뿐이면 그것이 본 상품
            // (추천/광고 상품이 섞이지 않은 경우 → 오인식 위험 없이 추출 성공률 향상)
            if (best && Object.keys(counts).length === 1) return best;
        }
        // 못 찾으면 빈값 — '가짜 채널(/main/)·아무 상품번호'로 엉뚱한 상품을 잡는 것보다 안전.
        return '';
    } catch (e) {
        return '';
    }
}

// 저장용 상세분석 경량화 — 리뷰 배열을 20개로 제한(목록 조회 비대화 방지)
function trimHtmlDetail(hd) {
    if (!hd || typeof hd !== 'object') return hd;
    try {
        var copy = Object.assign({}, hd);
        if (copy.reviewData && Array.isArray(copy.reviewData.reviews)) {
            copy.reviewData = Object.assign({}, copy.reviewData, { reviews: copy.reviewData.reviews.slice(0, 20) });
        }
        return copy;
    } catch (e) { return hd; }
}

// ===== 지역·키워드 합성 규칙 (플레이스 공용) =====
// ⚠️ 서버 `main._combine_region_keyword` 와 **같은 규칙**이어야 한다.
//    화면 미리보기가 서버와 다르면 「이렇게 조회됩니다」가 거짓말이 된다.
//    서버 규칙을 고치면 이 함수도 같이 고칠 것(추적 등록·플레이스 분석 두 화면이 이걸 쓴다).
//
// 규칙(2026-08-11 대표 확정 A안):
//   키워드가 이미 그 동네를 가리키면 안 붙이고, 아니면 지역을 앞에 붙인다.
//   '미사동' + '미사리맛집' → '미사리맛집'   (어간 '미사' 가 이미 있음)
//   '미사동' + '칼국수'     → '미사동 칼국수' (지역이 없으니 붙임 — 순위는 지역 키워드에서만 재현)
function placeRegionStem(region) {
    // 서버 sbiz365._region_stem + 합성 전용 시/군/구 제거까지(서버와 동일)
    var parts = String(region || '').trim().split(/\s+/);
    var tail = (parts[parts.length - 1] || '').replace(/[0-9]+/g, '');
    tail = tail.replace(/[동가읍면리]$/, '');
    return tail.replace(/(특별자치시|특별자치도|광역시|특별시|[시군구])$/, '').trim();
}
function placeCombineKeyword(region, keyword) {
    var reg = String(region || '').trim();
    var kw = String(keyword || '').trim();
    if (!reg || !kw) return kw;
    var norm = function (s) { return String(s).replace(/\s+/g, '').toLowerCase(); };
    var nk = norm(kw);
    if (nk.indexOf(norm(reg)) >= 0) return kw;              // 지역 표기가 통째로 있음
    var stem = placeRegionStem(reg);
    // ⚠️ 어간 1글자는 오탐 위험('신동'의 '신'이 '신메뉴'에 걸린다) → 2글자 이상만
    if (stem.length >= 2 && nk.indexOf(norm(stem)) >= 0) return kw;
    return reg + ' ' + kw;
}
// 상권 분석은 **행정동 단위**라 동까지 적어야 붙는다(시·군만 적으면 빠짐).
function placeRegionHasDong(region) {
    var parts = String(region || '').trim().split(/\s+/);
    var tail = (parts[parts.length - 1] || '').replace(/[0-9]+/g, '');
    return /[동가읍면리]$/.test(tail);
}

// ===== 화면에서만 받은 결과 모아 두기 (맞춤제안서 v3 · 2026-10-26) =====
// SEO 진단·파워링크 입찰가·AI 종합 의견은 각 화면 칸이 스스로 받아 온다(App 상태에 없다).
// 영업 자료 동시 생성이 제안서로 넘길 때 이 값들을 함께 보낸다 — 네이버·AI 를 다시 부르지 않는다.
// 검색·저장 보고서 전환마다 세대를 바꾼다. 같은 키워드라도 다른 상품/늦은 응답은 섞지 않는다.
window.ReportFacts = (function() {
    var current = null, values = {}, seq = 0;
    return {
        begin: function(keyword, productUrl) {
            current = { id: ++seq, keyword: keyword || '', productUrl: productUrl || '' };
            values = {};
        },
        ticket: function(keyword, productUrl) {
            return current && current.keyword === keyword &&
                (productUrl === undefined || current.productUrl === (productUrl || '')) ? current.id : null;
        },
        put: function(ticket, name, value) {
            if (!current || ticket !== current.id || !name) return;
            values[name] = value;
        },
        get: function(keyword, productUrl) {
            return current && current.keyword === keyword && current.productUrl === (productUrl || '')
                ? Object.assign({}, values) : {};
        },
        reset: function() { current = null; values = {}; ++seq; }
    };
})();
