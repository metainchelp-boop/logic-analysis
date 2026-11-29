/* ClientDashboard — 업체별 분석 관리 대시보드 v4.0 (AI 인사이트 탭 추가) */
window.ClientDashboard = function ClientDashboard({ currentUser, onRunAnalysis, onRegisterCompetitor, onDownloadReport, initialSearch, canEdit }) {
    const { useState, useEffect, useCallback } = React;

/* 2026-08-01~03 = 네이버 쇼핑 검색 API 종료 직후 수집 불능 기간(운영자 확정 2026-08-04).
   이 사흘의 순위 없음(NULL)은 '미노출'이 아니라 '수집 중단'으로 표기한다 — 실제 순위 하락으로
   오독되는 것을 막기 위함. 데이터는 삭제하지 않고 표기만 바꾼다. */
function isOutageRow(r) {
    var d = ((r && r.checked_at) || '').slice(0, 10);
    return !(r && r.rank_position) && d >= '2026-08-01' && d <= '2026-08-03';
}
function rankCellLabel(r) {
    if (r && r.rank_position) return r.rank_position + '위';
    return isOutageRow(r) ? '수집 중단' : '미노출';
}

    const [clients, setClients] = useState([]);
    const [rankOv, setRankOv] = useState({});   // 2차 확산: 업체별 순위 롤업(상태 점용, 실패 무해)
    const [selectedClient, setSelectedClient] = useState(null);
    const [analyses, setAnalyses] = useState([]);
    const [rankHistory, setRankHistory] = useState([]);
    const [analysisHistory, setAnalysisHistory] = useState([]);
    const [loading, setLoading] = useState(false);
    const [analyzing, setAnalyzing] = useState(false);
    const [activeKeyword, setActiveKeyword] = useState(null);
    const [activeAnalysis, setActiveAnalysis] = useState(null);
    const [viewMode, setViewMode] = useState('history');
    const [message, setMessage] = useState('');
    const [searchQuery, setSearchQuery] = useState('');
    /* 업체 종류 분리(2026-08-12 대표 지시 — 「스토어랑 플레이스가 같이 있으니 불편하다」).
       목록 자체를 갈라 본다. 고른 값은 사람별로 기억한다(매번 다시 누르지 않게). */
    const [vertical, setVertical] = useState(function() {
        try { return localStorage.getItem('cdVertical') || 'all'; } catch (e) { return 'all'; }
    });
    var setVerticalKeep = function(v) {
        setVertical(v);
        try { localStorage.setItem('cdVertical', v); } catch (e) {}
    };
    const [showExportMenu, setShowExportMenu] = useState(false);
    // 업체 삭제 확인 창 — { client, loading, data, error, deleting } · null 이면 닫힘(2026-11-28)
    const [delDialog, setDelDialog] = useState(null);
    // 창마다 번호 — 닫았다 다른 업체 창을 연 뒤 늦게 온 옛 응답이 새 창을 덮지 않게(교차검증 반영)
    const delReqRef = React.useRef(0);
    const exportMenuRef = React.useRef(null);
    const [aiInsights, setAiInsights] = useState(null);
    const [aiLoading, setAiLoading] = useState(false);
    const [aiSelectedKeyword, setAiSelectedKeyword] = useState(null);

    // 드롭다운 외부 클릭 시 닫기
    useEffect(function() {
        if (!showExportMenu) return;
        var handleClick = function(e) {
            if (exportMenuRef.current && !exportMenuRef.current.contains(e.target)) {
                setShowExportMenu(false);
            }
        };
        document.addEventListener('mousedown', handleClick);
        return function() { document.removeEventListener('mousedown', handleClick); };
    }, [showExportMenu]);

    /* 업체 목록 로드 */
    var loadClients = useCallback(function() {
        setLoading(true);
        api.get('/cd/my-clients').then(function(res) {
            if (res.success) setClients(res.data || []);
            setLoading(false);
        }).catch(function() { setLoading(false); });
    }, []);

    useEffect(function() { loadClients(); }, [loadClients]);

    /* initialSearch prop으로 순위추적에서 이동 시 해당 업체 자동 선택 */
    useEffect(function() {
        if (!initialSearch || !clients.length) return;
        var searchUrl = (initialSearch.productUrl || '').toLowerCase();
        var searchStore = (initialSearch.storeName || '').toLowerCase();
        if (!searchUrl && !searchStore) return;

        var matched = null;
        for (var i = 0; i < clients.length; i++) {
            var c = clients[i];
            var clientUrl = (c.naver_store_url || '').toLowerCase();
            var clientName = (c.name || '').toLowerCase();
            // URL 매칭 (부분 포함)
            if (searchUrl && clientUrl && (searchUrl.indexOf(clientUrl) !== -1 || clientUrl.indexOf(searchUrl) !== -1)) {
                matched = c; break;
            }
            // 스토어명 매칭
            if (searchStore && clientName && (searchStore.indexOf(clientName) !== -1 || clientName.indexOf(searchStore) !== -1)) {
                matched = c; break;
            }
        }
        if (matched) {
            selectClient(matched);
        } else if (searchStore) {
            setSearchQuery(searchStore);
        }
    }, [initialSearch, clients]);

    /* 업체 삭제 — 업체를 고른 뒤 머리의 「업체 삭제」에서만(2026-11-28 · 대표 결정 ①ⓐ ②ⓐ ③ⓐ).
       ⚠️ 목록 줄의 ✕ 를 뺐다 — 자동 분석 멈춤(▶/⏸) 바로 옆에 붙어 잘못 누르기 쉬웠다(신고 #262: 전산 연결 업체 5곳이 지워짐).
       누르면 서버가 함께 지워지는 건수와 전산 연결 여부를 알려 주고(/cd/{id}/delete-preview), 전산 연결 업체는 지울 수 없다고 막는다.
       최종 판정은 서버(삭제 경로가 다시 막음) — 이 창은 안내다. */
    var openDeleteDialog = function(client) {
        var _isViewer = currentUser && currentUser.role === 'viewer';
        // 관리팀(canEdit)뿐 아니라 영업사원도 '본인 영업 대상'을 삭제할 수 있다(완전 개인 모드).
        if (canEdit === false && !_isViewer) { toast.error('삭제 권한이 없습니다.'); return; }
        var req = ++delReqRef.current;
        var mine = function(next) { setDelDialog(function(prev) { return (prev && prev.req === req) ? next : prev; }); };
        setDelDialog({ client: client, loading: true, req: req });
        // quiet — 실패 이유는 확인 창 안에 한 번만 보인다(공통 빨간 알림과 겹치지 않게 · 2026-11-29)
        api.get('/cd/' + client.id + '/delete-preview', { quiet: true }).then(function(res) {
            if (res && res.success) mine({ client: client, data: res, req: req });
            else mine({ client: client, error: (res && res.detail) || '삭제할 수 있는지 확인하지 못했어요. 잠시 후 다시 시도해 주세요.', req: req });
        }).catch(function() { mine({ client: client, error: '서버에 연결하지 못했어요. 잠시 후 다시 시도해 주세요.', req: req }); });
    };
    var confirmDelete = function() {
        var d = delDialog;
        if (!d || !d.data || d.deleting || !d.data.erp_known || d.data.erp_linked) return;
        var mine = function(next) { setDelDialog(function(prev) { return (prev && prev.req === d.req) ? next : prev; }); };
        setDelDialog(Object.assign({}, d, { deleting: true }));
        api.del('/cd/' + d.client.id, { quiet: true }).then(function(res) {
            if (res && res.success) {
                if (selectedClient && selectedClient.id === d.client.id) {
                    setSelectedClient(null);
                    setActiveKeyword(null);
                    setActiveAnalysis(null);
                }
                mine(null);
                toast.success("'" + d.client.name + "'을(를) 삭제했어요.");
                loadClients();
            } else {
                mine(Object.assign({}, d, { deleting: false, data: null, error: (res && res.detail) || '삭제하지 못했어요.' }));
            }
        }).catch(function() { mine(Object.assign({}, d, { deleting: false, data: null, error: '서버에 연결하지 못했어요. 잠시 후 다시 시도해 주세요.' })); });
    };

    /* 업체 종류 — 'place' 가 아니면 전부 스토어(옛 행은 vertical 이 비어 있다).
       목록 배지(📍)가 쓰는 판정과 같은 규칙이라 화면 안에서 어긋나지 않는다. */
    var isPlaceClient = function(c) { return (c && c.vertical) === 'place'; };
    var placeCount = clients.filter(isPlaceClient).length;
    var storeCount = clients.length - placeCount;
    /* 한 종류만 있으면 버튼이 소음이라 감춘다. 감춘 상태에서 옛 선택(localStorage)이
       남아 목록이 텅 비면 되돌릴 방법이 없으므로, 감출 땐 '전체'로 취급한다. */
    var showVerticalTabs = placeCount > 0 && storeCount > 0;
    var effVertical = showVerticalTabs ? vertical : 'all';

    /* 업체 검색 필터 — **고른 종류 안에서만** 찾는다(검색 목록 자체를 분리) */
    var byVertical = clients.filter(function(c) {
        if (effVertical === 'place') return isPlaceClient(c);
        if (effVertical === 'store') return !isPlaceClient(c);
        return true;
    });
    var filteredClients = byVertical.filter(function(c) {
        if (!searchQuery.trim()) return true;
        var q = searchQuery.trim().toLowerCase();
        return (c.name || '').toLowerCase().indexOf(q) !== -1
            || (c.main_keywords || '').toLowerCase().indexOf(q) !== -1
            || (c.business_name || '').toLowerCase().indexOf(q) !== -1;
    });

    /* 업체 선택 → 저장된 분석 로드 (경량 summary 모드) */
    useEffect(function() {
        api.get('/cd/rank-overview').then(function(res) {
            if (res && res.success && res.data) {
                var m = {}; res.data.forEach(function(it) { m[it.id] = it; });
                setRankOv(m);
            }
        }).catch(function() {});
    }, []);

    var selectClient = function(client) {
        setSelectedClient(client);
        setActiveKeyword(null);
        setActiveAnalysis(null);
        setRankHistory([]);
        setAnalysisHistory([]);
        setAiInsights(null);
        setAiSelectedKeyword(null);
        setViewMode('history');
        loadAnalyses(client.id);
        loadAiInsights(client.id);
    };

    var loadAnalyses = function(clientId) {
        api.get('/cd/' + clientId + '/analysis?summary=true').then(function(res) {
            if (res.success) setAnalyses(res.data || []);
        }).catch(function() {});
    };

    /* AI 인사이트 로드 */
    var loadAiInsights = function(clientId) {
        setAiLoading(true);
        setAiInsights(null);
        api.get('/cd/' + clientId + '/ai-insights').then(function(res) {
            if (res.success) {
                setAiInsights(res.data || res);
                // 키워드별 인사이트가 있으면 첫 번째 키워드 자동 선택
                var kwInsights = (res.data || res).keywordInsights;
                if (kwInsights) {
                    var firstKw = Object.keys(kwInsights)[0];
                    if (firstKw) setAiSelectedKeyword(firstKw);
                }
            }
            setAiLoading(false);
        }).catch(function() { setAiLoading(false); });
    };

    /* 키워드별 고유 목록 추출 */
    var getUniqueKeywords = function() {
        var kwMap = {};
        analyses.forEach(function(a) {
            if (!kwMap[a.keyword] || a.analyzed_date > kwMap[a.keyword].analyzed_date) {
                kwMap[a.keyword] = a;
            }
        });
        return Object.values(kwMap);
    };

    /* 키워드 분석 실행 + 저장 */
    var runAnalysis = function(keyword, productUrl) {
        if (!selectedClient || !keyword) return;
        setAnalyzing(true);
        setMessage('');

        Promise.all([
            api.post('/keyword/volume', [keyword]).catch(function() { return null; }),
            api.post('/keywords/related', { keyword: keyword }).catch(function() { return null; }),
            api.post('/products/search', { keyword: keyword, count: 40 }).catch(function() { return null; }),
        ]).then(function(results) {
            var volRes = results[0];
            var relRes = results[1];
            var shopRes = results[2];

            var vol = (volRes && volRes.success && volRes.data && volRes.data[0]) ? volRes.data[0] : null;
            var totalVol = vol ? ((vol.monthlyPcQcCnt || 0) + (vol.monthlyMobileQcCnt || 0)) : 0;
            var prods = (shopRes && shopRes.success && shopRes.data) ? shopRes.data.products || [] : [];
            var rd = (relRes && relRes.success) ? relRes.data : null;
            var productCount = (shopRes && shopRes.success && shopRes.data) ? shopRes.data.total || prods.length : prods.length;

            var analysis = {};

            if (productCount > 0 && totalVol > 0) {
                var compIdx = (productCount / totalVol).toFixed(2);
                analysis.competitionIndex = {
                    compIndex: parseFloat(compIdx),
                    compLabel: compIdx < 0.5 ? '블루오션' : compIdx < 1.0 ? '보통' : '레드오션',
                    compColor: compIdx < 0.5 ? '#16a34a' : compIdx < 1.0 ? '#d97706' : '#dc2626',
                    productCount: productCount, searchVolume: totalVol
                };
            }
            if (prods.length > 0) {
                var prices = prods.map(function(p) { return p.price; }).filter(function(p) { return p > 0; });
                var avgPrice = prices.length > 0 ? Math.round(prices.reduce(function(a, b) { return a + b; }, 0) / prices.length) : 0;
                analysis.marketRevenue = { avgPrice: avgPrice, estimatedMonthly: avgPrice * totalVol };
            }
            if (totalVol > 0) {
                analysis.summaryCards = { totalVolume: totalVol, productCount: productCount, compLevel: analysis.competitionIndex ? analysis.competitionIndex.compLabel : '-' };
            }
            if (vol) {
                analysis.advertiserInfo = { adDepth: vol.plAvgDepth || 0, pcClicks: (vol.monthlyAvePcClkCnt || 0).toFixed(1), mobileClicks: (vol.monthlyAveMobileClkCnt || 0).toFixed(1), compIdx: vol.compIdx || '-' };
            }

            api.post('/cd/analyze', {
                client_id: selectedClient.id,
                keyword: keyword,
                product_url: productUrl || '',
                analysis_data: analysis,
                volume_data: volRes && volRes.success ? volRes.data : {},
                related_data: rd || {},
                shop_products: prods.slice(0, 20),
                advertiser_data: vol || {}
            }).then(function(saveRes) {
                setMessage(saveRes.message || '저장 완료');
                loadAnalyses(selectedClient.id);
                viewKeywordAnalysis(keyword);

                if (productUrl && prods.length > 0) {
                    var found = null;
                    var pid = extractPid(productUrl);
                    for (var i = 0; i < prods.length; i++) {
                        if (prods[i].product_id === pid || (prods[i].product_url && prods[i].product_url.indexOf(pid) !== -1)) {
                            found = { rank: prods[i].rank, page: 1 }; break;
                        }
                    }
                    if (found) {
                        api.post('/cd/rank-save', {
                            client_id: selectedClient.id, keyword: keyword,
                            product_url: productUrl, rank_position: found.rank, page_number: found.page
                        });
                    }
                }
                setAnalyzing(false);
            }).catch(function() { setAnalyzing(false); });
        }).catch(function() { setAnalyzing(false); });
    };

    /* 상품ID 추출 — 서버(naver_crawler.extract_product_id_from_url)와 동일한 3형식 인식.
       종전엔 /products/숫자 만 봐서 nvMid=·/catalog/ URL 이면 URL 전체가 pid 로 넘어가
       순위 매칭이 무조건 실패했다(2026-08-05 수정). */
    function extractPid(url) {
        var u = String(url || '');
        var m = u.match(/[?&]nvMid=(\d+)/);
        if (m) return m[1];
        m = u.match(/\/products\/(\d+)/);
        if (m) return m[1];
        m = u.match(/\/catalog\/(\d+)/);
        if (m) return m[1];
        return u;
    }

    /* 키워드별 분석 보기 (히스토리 + 순위 병렬 로드) */
    var viewKeywordAnalysis = function(keyword) {
        if (!selectedClient) return;
        setActiveKeyword(keyword);
        setViewMode('history');

        /* 병렬 로드: 히스토리 + 순위 이력을 동시에 요청 */
        var historyReq = api.get('/cd/' + selectedClient.id + '/history?keyword=' + encodeURIComponent(keyword)).catch(function() { return { success: false }; });
        var rankReq = api.get('/cd/' + selectedClient.id + '/rank-history?keyword=' + encodeURIComponent(keyword)).catch(function() { return { success: false }; });

        Promise.all([historyReq, rankReq]).then(function(results) {
            if (results[0] && results[0].success) setAnalysisHistory(results[0].data || []);
            if (results[1] && results[1].success) setRankHistory(results[1].data || []);
        });
    };

    /* HTML 보고서 다운로드 — 저장된 HTML 사용 */
    var downloadReport = function(dateStr) {
        if (!selectedClient || !activeKeyword) return;
        var targetDate = dateStr || (activeAnalysis && activeAnalysis.analyzed_date) || '';
        if (!targetDate) { alert('보고서 날짜를 확인할 수 없습니다.'); return; }

        api.get('/cd/' + selectedClient.id + '/report-html?keyword=' + encodeURIComponent(activeKeyword) + '&date=' + targetDate)
            .then(function(res) {
                if (res.success && res.html) {
                    var blob = new Blob([res.html], { type: 'text/html;charset=utf-8' });
                    var a = document.createElement('a');
                    a.href = URL.createObjectURL(blob);
                    a.download = (selectedClient.name || '업체') + '_' + activeKeyword + '_보고서_' + targetDate + '.html';
                    a.click();
                    URL.revokeObjectURL(a.href);
                } else {
                    alert('해당 날짜의 HTML 보고서가 없습니다.\n분석 탭에서 업체 저장 시 보고서가 자동 생성됩니다.');
                }
            }).catch(function() {
                alert('보고서를 불러올 수 없습니다.');
            });
    };

    var exportReport = function() {
        downloadReport(null);
    };

    function _fmt(n) { return n != null ? Number(n).toLocaleString('ko-KR') : '-'; }

    /* ========== 순위 이력 이미지 내보내기 ========== */
    var exportRankImage = function(days) {
        setShowExportMenu(false);
        if (!selectedClient || !activeKeyword || rankHistory.length === 0) return;
        // 공용 헬퍼로 통합 — 순위 추적 페이지와 동일한 이미지 생성
        window.exportRankHistoryImage({
            rows: rankHistory,
            storeName: selectedClient.name || '업체명',
            keyword: activeKeyword,
            storeUrl: selectedClient.naver_store_url || '',
            days: days
        });
    };


    var uniqueKeywords = getUniqueKeywords();

    /* ==================== 렌더링 ==================== */
    return (
        <div style={{ minHeight: 'calc(100vh - 60px)', background: '#f0f2f5' }}>
            <div className="container cd-layout" style={{ display: 'flex', gap: 20, paddingTop: 20, minHeight: 'calc(100vh - 80px)' }}>
                {/* 좌측: 업체 목록 */}
                <div className="cd-sidebar" style={{ width: 280, flexShrink: 0 }}>
                    <div className="card" style={{ padding: 16 }}>
                        <div style={{ fontSize: 16, fontWeight: 700, marginBottom: showVerticalTabs ? 8 : 12 }}>
                            {(currentUser && currentUser.role === 'viewer') ? '내 영업 대상' : '내 업체 목록'} ({byVertical.length})
                        </div>
                        {showVerticalTabs && (
                            <div style={{ display: 'flex', gap: 4, marginBottom: 10, background: '#f1f5f9', borderRadius: 8, padding: 3 }}>
                                {[
                                    { k: 'all', label: '전체', n: clients.length },
                                    { k: 'store', label: '🛒 스토어', n: storeCount },
                                    { k: 'place', label: '📍 플레이스', n: placeCount }
                                ].map(function(t) {
                                    var on = effVertical === t.k;
                                    return (
                                        <button key={t.k} type="button"
                                            onClick={function() { setVerticalKeep(t.k); }}
                                            title={t.k === 'store' ? '스마트스토어 — 쇼핑 순위'
                                                 : (t.k === 'place' ? '스마트플레이스 — 지도 순위' : '스토어·플레이스 전부')}
                                            style={{
                                                flex: 1, border: 0, cursor: 'pointer', borderRadius: 6,
                                                padding: '6px 4px', fontSize: 11.5, fontWeight: 800,
                                                background: on ? '#fff' : 'transparent',
                                                color: on ? '#1d4ed8' : '#64748b',
                                                boxShadow: on ? '0 1px 3px rgba(15,23,42,.12)' : 'none',
                                                whiteSpace: 'nowrap'
                                            }}>
                                            {t.label} <span style={{ fontVariantNumeric: 'tabular-nums', opacity: .75 }}>{t.n}</span>
                                        </button>
                                    );
                                })}
                            </div>
                        )}
                        {/* ⚠️ 검색칸 노출은 **고른 종류가 아니라 전체 개수**로 판단한다.
                            종류별 개수로 하면 탭을 옮기는 순간 칸이 사라지는데, 이미 친 검색어는
                            그대로 걸려 있어 「검색 결과가 없습니다」만 뜨고 지울 방법이 없어진다. */}
                        {clients.length > 3 && (
                            <input className="form-input"
                                placeholder={effVertical === 'place' ? '플레이스 업체 검색...'
                                           : (effVertical === 'store' ? '스토어 업체 / 키워드 검색...' : '업체명 / 키워드 검색...')}
                                value={searchQuery}
                                onChange={function(e) { setSearchQuery(e.target.value); }}
                                style={{ width: '100%', marginBottom: 10, fontSize: 13, padding: '8px 12px' }}
                            />
                        )}
                        {loading && <div style={{ color: '#64748b', fontSize: 13 }}>로딩 중...</div>}
                        {!loading && clients.length === 0 && (
                            <div style={{ color: '#94a3b8', fontSize: 13, padding: '20px 0', textAlign: 'center' }}>
                                {(currentUser && currentUser.role === 'viewer')
                                    ? <span>등록된 영업 대상이 없습니다.<br />분석 탭에서 영업 대상을 분석해 저장하세요.</span>
                                    : <span>등록된 업체가 없습니다.<br />분석 탭에서 업체를 등록해주세요.</span>}
                            </div>
                        )}
                        {!loading && clients.length > 0 && filteredClients.length === 0 && (
                            <div style={{ color: '#94a3b8', fontSize: 13, padding: '20px 0', textAlign: 'center' }}>
                                {byVertical.length === 0
                                    ? <span>{effVertical === 'place' ? '플레이스' : '스토어'} 업체가 없습니다.<br />
                                        <button type="button" onClick={function() { setVerticalKeep('all'); }}
                                            style={{ marginTop: 8, border: 0, background: '#eff6ff', color: '#1d4ed8', fontWeight: 800, fontSize: 12, borderRadius: 6, padding: '5px 10px', cursor: 'pointer' }}>
                                            전체 보기
                                        </button></span>
                                    : '검색 결과가 없습니다.'}
                            </div>
                        )}
                        <div style={{ maxHeight: 'calc(100vh - 220px)', overflowY: 'auto' }}>
                        {filteredClients.map(function(c) {
                            var isActive = selectedClient && selectedClient.id === c.id;
                            return (
                                <div key={c.id} onClick={function() { selectClient(c); }}
                                    style={{
                                        padding: '12px 14px', borderRadius: 8, cursor: 'pointer', marginBottom: 6,
                                        background: isActive ? '#3b82f6' : '#f8fafc',
                                        color: isActive ? '#fff' : '#1e293b',
                                        border: '1px solid ' + (isActive ? '#3b82f6' : '#e2e8f0'),
                                        transition: 'all 0.15s'
                                    }}>
                                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start' }}>
                                        <div style={{ flex: 1, minWidth: 0 }}>
                                            <div style={{ fontWeight: 600, fontSize: 14, display: 'flex', alignItems: 'center', gap: 6 }}>
                                                {c.vertical === 'place'
                                                    ? <span title="플레이스 업체 — 이 화면에서 순위 확인, 분석은 플레이스 분석 탭">📍</span>
                                                    : (function() {
                                                        var ov = rankOv[c.id];
                                                        if (!ov || !ov.keywords) return null;
                                                        var col = ov.exposed === 0 ? '#f59e0b' : (ov.down > ov.up ? '#dc2626' : '#16a34a');
                                                        var tip = ov.exposed === 0 ? '추적 중인데 노출 0 — 점검 필요' : ('노출 ' + ov.exposed + '/' + ov.keywords + ' · ▲' + ov.up + ' ▼' + ov.down);
                                                        return <span title={tip} style={{ width: 8, height: 8, borderRadius: '50%', background: col, flexShrink: 0, display: 'inline-block' }} />;
                                                    })()}
                                                <span style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{c.name || c.business_name}</span>
                                            </div>
                                            {currentUser && (currentUser.role === 'admin' || currentUser.role === 'superadmin') && (
                                                <div style={{ fontSize: 11, color: '#a78bfa', fontWeight: 700, marginTop: 2 }}>👤 담당자: {c.manager_name || '-'}</div>
                                            )}
                                            <div style={{ fontSize: 11, opacity: 0.7, marginTop: 2 }}>
                                                {c.unique_keyword_count > 0 ? '키워드 ' + c.unique_keyword_count + '개' : ''}
                                                {c.total_analysis_days > 0 ? ' | ' + c.total_analysis_days + '일 분석' : ''}
                                                {!c.unique_keyword_count && !c.total_analysis_days ? '미분석' : ''}
                                            </div>
                                            {c.main_keywords && (
                                                <div style={{ fontSize: 11, opacity: 0.6, marginTop: 4, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{c.main_keywords}</div>
                                            )}
                                            {c.days_left != null && (
                                                <div style={{ fontSize: 10, fontWeight: 800, marginTop: 4, color: isActive ? '#fdba74' : '#c2410c' }}
                                                    title="영업 대상은 30일 후 자동 삭제됩니다">⏳ {c.days_left}일 후 자동 삭제</div>
                                            )}
                                        </div>
                                        {canEdit !== false && <button onClick={function(e) {
                                                e.stopPropagation();
                                                /* 자동분석 토글(호출 다이어트) — 계약만료·환불·홀딩 등 관리 중단 업체는
                                                   매일 자동분석·순위추적에서 제외해 API 호출을 아낀다 */
                                                var next = (c.auto_analysis === 0) ? 1 : 0;
                                                var label = next === 0 ? '중지' : '재개';
                                                if (!window.confirm('"' + (c.name || c.business_name) + '" 업체의 일일 자동분석·순위추적을 ' + label + '할까요?' + (next === 0 ? '\n(계약만료·환불·홀딩 등 관리 중단 업체 권장 — 기록·조회는 그대로 유지됩니다)' : ''))) return;
                                                api.put('/clients/' + c.id, { auto_analysis: next }).then(function(res) {
                                                    if (res && (res.success === undefined || res.success)) {
                                                        c.auto_analysis = next;
                                                        setMessage('자동분석 ' + label + ': ' + (c.name || c.business_name));
                                                        if (typeof loadClients === 'function') loadClients();
                                                    } else { setMessage('변경 실패: ' + ((res && res.detail) || '오류')); }
                                                }).catch(function(err) { setMessage('변경 실패: ' + (err.message || '네트워크 오류')); });
                                            }}
                                            title={c.auto_analysis === 0 ? '자동분석 중지됨 — 클릭 시 재개' : '자동분석 중 — 클릭 시 중지(관리 중단 업체용)'}
                                            style={{
                                                background: 'none', border: 'none', cursor: 'pointer', padding: '2px 4px',
                                                fontSize: 13, flexShrink: 0, lineHeight: 1,
                                                color: c.auto_analysis === 0 ? '#f59e0b' : (isActive ? 'rgba(255,255,255,0.5)' : '#cbd5e1'),
                                            }}
                                        >{c.auto_analysis === 0 ? '⏸' : '▶'}</button>}
                                        {/* ✕ 삭제 버튼은 2026-11-28 에 뺐다 — 업체를 고른 뒤 머리의 「업체 삭제」로(대표 결정 ③ⓐ) */}
                                    </div>
                                </div>
                            );
                        })}
                        </div>
                    </div>
                </div>

                {/* 우측: 분석 내용 */}
                <div className="cd-main" style={{ flex: 1, minWidth: 0 }}>
                    {!selectedClient && (
                        <div className="card" style={{ padding: 40, textAlign: 'center', color: '#94a3b8' }}>
                            <div style={{ fontSize: 48, marginBottom: 12 }}>📊</div>
                            <div style={{ fontSize: 16 }}>{(currentUser && currentUser.role === 'viewer') ? '좌측에서 영업 대상을 선택하세요' : '좌측에서 업체를 선택하세요'}</div>
                            <div style={{ fontSize: 13, marginTop: 8 }}>{(currentUser && currentUser.role === 'viewer') ? '분석 탭에서 영업 대상을 분석·저장하면 여기에 표시됩니다.' : '분석 탭에서 키워드 분석 후 업체를 등록하면 여기에 표시됩니다.'}</div>
                        </div>
                    )}

                    {selectedClient && (
                        <div>
                            {/* 업체 헤더 */}
                            <div className="card" style={{ padding: 20, marginBottom: 16 }}>
                                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                                    <div>
                                        <div style={{ fontSize: 20, fontWeight: 700 }}>
                                            {selectedClient.vertical === 'place' && <span title="플레이스 업체" style={{ marginRight: 6 }}>📍</span>}
                                            {selectedClient.name}
                                            {selectedClient.vertical === 'place' && <span style={{ fontSize: 11, fontWeight: 800, color: '#1d4ed8', background: '#eff6ff', border: '1px solid #bfdbfe', borderRadius: 999, padding: '2px 9px', marginLeft: 8, verticalAlign: 3 }}>플레이스</span>}
                                        </div>
                                        <div style={{ fontSize: 13, color: '#64748b', marginTop: 4 }}>
                                            {selectedClient.main_keywords && <span>키워드: {selectedClient.main_keywords}</span>}
                                            {selectedClient.naver_store_url && <span style={{ marginLeft: 12 }}>URL: {(function() { try { var u = new URL(selectedClient.naver_store_url); if (u.hostname.indexOf('smartstore.naver.com') !== -1) return u.origin + u.pathname; } catch(e) {} return selectedClient.naver_store_url.length > 60 ? selectedClient.naver_store_url.slice(0, 60) + '...' : selectedClient.naver_store_url; })()}</span>}
                                        </div>
                                    </div>
                                    <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'flex-end', gap: 10 }}>
                                        <div style={{ fontSize: 12, color: '#94a3b8' }}>
                                            {selectedClient.last_analyzed && '마지막 분석: ' + selectedClient.last_analyzed.slice(0, 10)}
                                        </div>
                                        {(canEdit !== false || (currentUser && currentUser.role === 'viewer')) && (
                                            <button type="button" className="cd-delete-btn" onClick={function() { openDeleteDialog(selectedClient); }}
                                                style={{ background: '#fff', border: '1px solid #fecaca', color: '#dc2626', borderRadius: 8,
                                                         padding: '6px 12px', fontSize: 13, fontWeight: 600, cursor: 'pointer', minHeight: 36 }}>
                                                {(currentUser && currentUser.role === 'viewer') ? '영업 대상 삭제' : '업체 삭제'}
                                            </button>
                                        )}
                                    </div>
                                </div>
                            </div>

                            {/* 📍 플레이스 업체 — 스토어 분석 스키마 대신 플레이스 축(통합 뷰, 2026-08-05) */}
                            {selectedClient.vertical === 'place' && window.PlaceClientPanel &&
                                React.createElement(window.PlaceClientPanel, { client: selectedClient })}

                            {/* 경쟁사 비교 (광고주 vs 경쟁사) — 무손실: 미등록 시 슬롯만 표시 */}
                            {selectedClient.vertical !== 'place' && window.CompetitorCompareSection && React.createElement(window.CompetitorCompareSection, {
                                client: selectedClient,
                                canEdit: canEdit,
                                isViewer: currentUser && currentUser.role === 'viewer',
                                onRegisterCompetitor: onRegisterCompetitor
                            })}

                            {/* 새 분석 실행 폼 (viewer는 숨김 · 플레이스 업체는 플레이스 분석 탭에서) */}
                            {selectedClient.vertical !== 'place' && canEdit !== false && <AnalysisForm
                                client={selectedClient}
                                onAnalyze={onRunAnalysis ? function(keyword, productUrl) {
                                    /* 분석 탭으로 전환하여 실제 분석 실행 + 자동 저장 */
                                    var params = {
                                        keyword: keyword,
                                        productUrl: productUrl || '',
                                        companyName: selectedClient.name || '',
                                        clientId: selectedClient.id,
                                        detailHtml: selectedClient.detail_html || ''  // #1: 저장된 상세HTML 재사용
                                    };
                                    onRunAnalysis(params);
                                } : runAnalysis}
                                analyzing={analyzing}
                                message={message}
                            />}

                            {/* 키워드 목록 (pill 버튼) — 스토어 업체 전용 */}
                            {selectedClient.vertical !== 'place' && uniqueKeywords.length > 0 && (
                                <div className="card" style={{ padding: 16, marginBottom: 16 }}>
                                    <div style={{ fontSize: 15, fontWeight: 600, marginBottom: 12 }}>분석 키워드 ({uniqueKeywords.length}개)</div>
                                    <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
                                        {uniqueKeywords.map(function(a, i) {
                                            var isActive = activeKeyword === a.keyword;
                                            return (
                                                <button key={i} onClick={function() { viewKeywordAnalysis(a.keyword); }}
                                                    style={{
                                                        padding: '8px 16px', borderRadius: 20, cursor: 'pointer', fontSize: 13,
                                                        background: isActive ? '#3b82f6' : '#f1f5f9',
                                                        color: isActive ? '#fff' : '#475569',
                                                        border: isActive ? '1px solid #3b82f6' : '1px solid #e2e8f0'
                                                    }}>
                                                    {a.keyword}
                                                    <span style={{ fontSize: 11, opacity: 0.7, marginLeft: 6 }}>{(a.analyzed_date || '').slice(0, 10)}</span>
                                                </button>
                                            );
                                        })}
                                    </div>
                                </div>
                            )}

                            {/* 보기 모드 전환 탭 — 스토어 업체 전용 */}
                            {selectedClient.vertical !== 'place' && <div style={{ display: 'flex', gap: 8, marginBottom: 16 }}>
                                <button onClick={function() { setViewMode('history'); }}
                                    style={{
                                        padding: '8px 18px', borderRadius: 8, fontSize: 13, fontWeight: 600, cursor: 'pointer',
                                        background: viewMode === 'history' ? '#3b82f6' : '#fff',
                                        color: viewMode === 'history' ? '#fff' : '#475569',
                                        border: viewMode === 'history' ? 'none' : '1px solid #e2e8f0',
                                    }}>{'📊'} 일자별 추이 {activeKeyword ? '(' + analysisHistory.length + '일)' : ''}</button>
                                <button onClick={function() { setViewMode('rank'); }}
                                    style={{
                                        padding: '8px 18px', borderRadius: 8, fontSize: 13, fontWeight: 600, cursor: 'pointer',
                                        background: viewMode === 'rank' ? '#3b82f6' : '#fff',
                                        color: viewMode === 'rank' ? '#fff' : '#475569',
                                        border: viewMode === 'rank' ? 'none' : '1px solid #e2e8f0',
                                    }}>{'📈'} 순위 이력 {activeKeyword ? '(' + rankHistory.length + '건)' : ''}</button>
                                <button onClick={function() { setViewMode('insights'); }}
                                    style={{
                                        padding: '8px 18px', borderRadius: 8, fontSize: 13, fontWeight: 600, cursor: 'pointer',
                                        background: viewMode === 'insights' ? '#7C3AED' : '#fff',
                                        color: viewMode === 'insights' ? '#fff' : '#7C3AED',
                                        border: viewMode === 'insights' ? 'none' : '1px solid #DDD6FE',
                                    }}>{'🤖'} AI 인사이트</button>
                                <div style={{ flex: 1 }} />
                            </div>}

                            {/* 키워드 선택 시 상세 보기 (일자별/순위) */}
                            {activeKeyword && (viewMode === 'history' || viewMode === 'rank') && (
                                <div>

                                    {/* 일자별 추이 테이블 */}
                                    {viewMode === 'history' && (
                                        <div className="card" style={{ padding: 20 }}>
                                            <div style={{ fontSize: 16, fontWeight: 700, marginBottom: 16 }}>"{activeKeyword}" 일자별 분석 추이</div>
                                            {analysisHistory.length === 0 ? (
                                                <div style={{ textAlign: 'center', padding: 30, color: '#94a3b8', fontSize: 13 }}>
                                                    아직 누적된 분석 데이터가 없습니다. 매일 분석을 실행하면 여기에 추이가 표시됩니다.
                                                </div>
                                            ) : (
                                                <div className="table-wrap" style={{ overflowX: 'auto' }}>
                                                    <table style={{ minWidth: 750, fontSize: 13, whiteSpace: 'nowrap' }}>
                                                        <thead>
                                                            <tr>
                                                                <th style={{ whiteSpace: 'nowrap' }}>날짜</th>
                                                                <th style={{ textAlign: 'right', whiteSpace: 'nowrap' }}>검색량</th>
                                                                <th style={{ textAlign: 'right', whiteSpace: 'nowrap' }}>PC 클릭</th>
                                                                <th style={{ textAlign: 'right', whiteSpace: 'nowrap' }}>모바일 클릭</th>
                                                                <th style={{ textAlign: 'right', whiteSpace: 'nowrap' }}>경쟁지수</th>
                                                                <th style={{ textAlign: 'center', whiteSpace: 'nowrap' }}>경쟁수준</th>
                                                                <th style={{ textAlign: 'center', whiteSpace: 'nowrap' }}>광고 경쟁강도</th>
                                                                <th style={{ textAlign: 'center', whiteSpace: 'nowrap' }}>보고서</th>
                                                            </tr>
                                                        </thead>
                                                        <tbody>
                                                            {analysisHistory.slice().reverse().map(function(h, i, arr) {
                                                                /* 최신이 위 → 더 과거(아래쪽, i+1)와 비교해 변동 계산 */
                                                                var prevH = arr[i + 1] || null;
                                                                var compIdxDiff = (prevH && h.comp_index != null && prevH.comp_index != null) ? (h.comp_index - prevH.comp_index).toFixed(2) : null;
                                                                /* 경쟁수준 퍼센트 색상 */
                                                                var cpVal = h.comp_percent;
                                                                var cpColor = cpVal != null ? (cpVal <= 30 ? '#16a34a' : cpVal <= 70 ? '#ca8a04' : '#dc2626') : '#64748b';
                                                                var cpBg = cpVal != null ? (cpVal <= 30 ? '#dcfce7' : cpVal <= 70 ? '#fef9c3' : '#fee2e2') : '#f1f5f9';
                                                                var cpLabel = cpVal != null ? (cpVal <= 30 ? '블루오션' : cpVal <= 70 ? '보통' : '레드오션') : '-';
                                                                /* 광고 경쟁강도 배지 색상 */
                                                                var adIdx = h.ad_comp_idx || '-';
                                                                var adColor = adIdx === '높음' || adIdx === 'HIGH' ? '#dc2626' : adIdx === '중간' || adIdx === 'MEDIUM' ? '#ca8a04' : adIdx === '낮음' || adIdx === 'LOW' ? '#16a34a' : '#64748b';
                                                                var adBg = adIdx === '높음' || adIdx === 'HIGH' ? '#fee2e2' : adIdx === '중간' || adIdx === 'MEDIUM' ? '#fef9c3' : adIdx === '낮음' || adIdx === 'LOW' ? '#dcfce7' : '#f1f5f9';
                                                                return (
                                                                    <tr key={i}>
                                                                        <td style={{ fontWeight: 600, whiteSpace: 'nowrap' }}>{h.date}</td>
                                                                        <td style={{ textAlign: 'right', whiteSpace: 'nowrap' }}>{h.search_volume || '-'}</td>
                                                                        <td style={{ textAlign: 'right', whiteSpace: 'nowrap' }}>{h.pc_clicks || '-'}</td>
                                                                        <td style={{ textAlign: 'right', whiteSpace: 'nowrap' }}>{h.mobile_clicks || '-'}</td>
                                                                        <td style={{ textAlign: 'right', whiteSpace: 'nowrap' }}>
                                                                            {h.comp_index != null ? h.comp_index : '-'}
                                                                            {compIdxDiff && compIdxDiff != '0.00' && (
                                                                                <span style={{ fontSize: 11, marginLeft: 4, color: compIdxDiff > 0 ? '#dc2626' : '#16a34a' }}>
                                                                                    {compIdxDiff > 0 ? '+' : ''}{compIdxDiff}
                                                                                </span>
                                                                            )}
                                                                        </td>
                                                                        <td style={{ textAlign: 'center', whiteSpace: 'nowrap' }}>
                                                                            {cpVal != null ? (
                                                                                <span style={{ padding: '2px 6px', borderRadius: 10, fontSize: 11, fontWeight: 600, background: cpBg, color: cpColor }}>
                                                                                    {cpLabel} {cpVal}%
                                                                                </span>
                                                                            ) : '-'}
                                                                        </td>
                                                                        <td style={{ textAlign: 'center', whiteSpace: 'nowrap' }}>
                                                                            <span style={{ padding: '2px 6px', borderRadius: 10, fontSize: 11, fontWeight: 600, background: adBg, color: adColor }}>
                                                                                {adIdx}
                                                                            </span>
                                                                        </td>
                                                                        <td style={{ textAlign: 'center' }}>
                                                                            <button onClick={function() {
                                                                                    var row = (analyses || []).find(function(a) {
                                                                                        return a.analyzed_date === h.date && (!activeKeyword || a.keyword === activeKeyword);
                                                                                    });
                                                                                    if (row && onDownloadReport) {
                                                                                        onDownloadReport(Object.assign({}, row, {
                                                                                            client_id: selectedClient ? selectedClient.id : null,
                                                                                            companyName: selectedClient ? selectedClient.name : ''
                                                                                        }));
                                                                                    } else {
                                                                                        downloadReport(h.date);
                                                                                    }
                                                                                }}
                                                                                style={{
                                                                                    padding: '4px 10px', borderRadius: 6, fontSize: 11, cursor: 'pointer',
                                                                                    background: '#f0f9ff', color: '#0369a1', border: '1px solid #bae6fd',
                                                                                    fontWeight: 600
                                                                                }}>HTML</button>
                                                                        </td>
                                                                    </tr>
                                                                );
                                                            })}
                                                        </tbody>
                                                    </table>
                                                </div>
                                            )}
                                        </div>
                                    )}

                                    {/* 순위 이력 */}
                                    {viewMode === 'rank' && (
                                        <div className="card" style={{ padding: 20 }}>
                                            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 16 }}>
                                                <div style={{ fontSize: 16, fontWeight: 700 }}>"{activeKeyword}" 순위 추적 이력</div>
                                                <div ref={exportMenuRef} style={{ position: 'relative' }}>
                                                    <button onClick={function() { setShowExportMenu(!showExportMenu); }}
                                                        style={{
                                                            padding: '6px 14px', borderRadius: 8, fontSize: 12, fontWeight: 600, cursor: 'pointer',
                                                            background: '#f0f9ff', color: '#0369a1', border: '1px solid #bae6fd',
                                                            display: 'flex', alignItems: 'center', gap: 6
                                                        }}>
                                                        {'📸'} 이미지 저장 {'▾'}
                                                    </button>
                                                    {showExportMenu && (
                                                        <div style={{
                                                            position: 'absolute', top: '100%', right: 0, marginTop: 4, zIndex: 100,
                                                            background: '#fff', borderRadius: 10, boxShadow: '0 4px 20px rgba(0,0,0,0.15)',
                                                            border: '1px solid #e2e8f0', minWidth: 160, overflow: 'hidden'
                                                        }}>
                                                            {[
                                                                { label: '최근 7일', days: 7 },
                                                                { label: '최근 30일', days: 30 },
                                                                { label: '최근 60일', days: 60 },
                                                                { label: '전체 기간', days: 0 },
                                                            ].map(function(opt) {
                                                                return React.createElement('button', {
                                                                    key: opt.days,
                                                                    onClick: function() { exportRankImage(opt.days); },
                                                                    style: {
                                                                        display: 'block', width: '100%', padding: '10px 16px',
                                                                        background: 'none', border: 'none', borderBottom: '1px solid #f1f5f9',
                                                                        textAlign: 'left', fontSize: 13, cursor: 'pointer', color: '#334155',
                                                                        fontWeight: 500
                                                                    },
                                                                    onMouseOver: function(e) { e.target.style.background = '#f0f9ff'; },
                                                                    onMouseOut: function(e) { e.target.style.background = 'none'; }
                                                                }, opt.label);
                                                            })}
                                                        </div>
                                                    )}
                                                </div>
                                            </div>
                                            {rankHistory.length === 0 ? (
                                                <div style={{ textAlign: 'center', padding: 40, color: '#94a3b8', fontSize: 13 }}>
                                                    <div style={{ fontSize: 32, marginBottom: 12 }}>📊</div>
                                                    <div style={{ fontWeight: 600, marginBottom: 6, color: '#64748b' }}>아직 수집된 순위 데이터가 없습니다</div>
                                                    <div>스케줄러가 6시간 간격으로 자동 수집하며, 매일 오전 7시 전체 분석 시에도 함께 수집됩니다.</div>
                                                </div>
                                            ) : (
                                            <div className="table-wrap">
                                                <table>
                                                    <thead><tr><th>날짜</th><th>순위</th><th>유형</th></tr></thead>
                                                    <tbody>
                                                        {rankHistory.slice().reverse().map(function(r, i, arr) {
                                                            var prevR = arr[i + 1] || null;
                                                            var diff = (prevR && r.rank_position && prevR.rank_position) ? prevR.rank_position - r.rank_position : null;
                                                            return (
                                                                <tr key={i}>
                                                                    <td>{(r.checked_at || '').slice(0, 16)}</td>
                                                                    <td style={{ fontWeight: 700, color: isOutageRow(r) ? '#94a3b8' : undefined, fontStyle: isOutageRow(r) ? 'italic' : undefined }}>
                                                                        {rankCellLabel(r)}
                                                                        {diff != null && diff !== 0 && (
                                                                            <span style={{ fontSize: 11, marginLeft: 6, color: diff > 0 ? '#16a34a' : '#dc2626' }}>
                                                                                {diff > 0 ? '▲' + diff : '▼' + Math.abs(diff)}
                                                                            </span>
                                                                        )}
                                                                    </td>
                                                                    <td>{r.check_type === 'manual' ? '수동' : '자동'}</td>
                                                                </tr>
                                                            );
                                                        })}
                                                    </tbody>
                                                </table>
                                            </div>
                                            )}
                                        </div>
                                    )}
                                </div>
                            )}

                            {/* ===== 키워드 미선택 + history/rank 모드 안내 (스토어 전용) ===== */}
                            {selectedClient.vertical !== 'place' && !activeKeyword && (viewMode === 'history' || viewMode === 'rank') && (
                                <div className="card" style={{ padding: 40, textAlign: 'center', color: '#94a3b8' }}>
                                    <div style={{ fontSize: 32, marginBottom: 12 }}>{'👆'}</div>
                                    <div style={{ fontSize: 14, fontWeight: 500 }}>위에서 키워드를 선택하면 {viewMode === 'history' ? '일자별 추이' : '순위 이력'}가 표시됩니다.</div>
                                </div>
                            )}

                            {/* ===== AI 인사이트 탭 ===== */}
                            {selectedClient.vertical !== 'place' && viewMode === 'insights' && (
                                <AiInsightsView
                                    aiLoading={aiLoading}
                                    aiInsights={aiInsights}
                                    aiSelectedKeyword={aiSelectedKeyword}
                                    setAiSelectedKeyword={setAiSelectedKeyword}
                                />
                            )}
                        </div>
                    )}
                </div>
            </div>
            {delDialog && React.createElement(window.ClientDeleteDialog, {
                state: delDialog,
                label: (currentUser && currentUser.role === 'viewer') ? '영업 대상' : '업체',
                onCancel: function() { if (!delDialog.deleting) setDelDialog(null); },
                onConfirm: confirmDelete,
            })}
        </div>
    );
};

/* ==================== 업체 삭제 확인 창 (2026-11-28) ====================
   - 전산 연결 업체: 지울 수 없다고만 알린다(버튼 하나 「확인」).
   - 그 밖: 함께 지워지는 것을 건수로 보여 주고, 빨간 버튼 이름에 보고서 건수를 넣는다(무엇이 지워지는지 알고 누르게).
   UX/UI [46] 되돌릴 수 없는 일은 확인 · [47] 위험 버튼은 떨어뜨리고 색 다르게 · 사전 p11 모달(버튼 두 개까지). */
window.ClientDeleteDialog = function ClientDeleteDialog({ state, label, onCancel, onConfirm }) {
    const { useEffect, useRef } = React;
    const firstBtn = useRef(null);
    useEffect(function() {
        var onKey = function(e) { if (e.key === 'Escape') onCancel(); };
        document.addEventListener('keydown', onKey);
        return function() { document.removeEventListener('keydown', onKey); };
    }, [onCancel]);
    useEffect(function() { if (firstBtn.current) firstBtn.current.focus(); }, [state.loading, state.error, state.data]);
    var d = state.data;
    var name = (state.client && state.client.name) || label;
    var btn = function(kind) {
        var base = { fontSize: 14, borderRadius: 8, padding: '9px 14px', cursor: 'pointer', minHeight: 44 };
        if (kind === 'danger') return Object.assign(base, { background: '#dc2626', border: '1px solid #dc2626', color: '#fff', fontWeight: 700 });
        if (kind === 'primary') return Object.assign(base, { background: '#2563eb', border: '1px solid #2563eb', color: '#fff', fontWeight: 700 });
        return Object.assign(base, { background: '#fff', border: '1px solid #e2e8f0', color: '#0f172a' });
    };
    var row = function(k, v) {
        return [<span key={k + 'k'}>{k}</span>, <b key={k + 'v'} style={{ textAlign: 'right', fontVariantNumeric: 'tabular-nums' }}>{v}</b>];
    };
    var body;
    if (state.loading) {
        body = [<h3 key="t" style={{ margin: 0, fontSize: 18 }}>삭제할 수 있는지 확인하고 있어요</h3>,
                <p key="p" style={{ margin: 0, color: '#64748b', fontSize: 14 }}>잠시만 기다려 주세요.</p>,
                <div key="a" style={{ display: 'flex', justifyContent: 'flex-end' }}><button type="button" ref={firstBtn} style={btn()} onClick={onCancel}>취소</button></div>];
    } else if (state.error) {
        body = [<h3 key="t" style={{ margin: 0, fontSize: 18 }}>'{name}'을(를) 삭제하지 못했어요</h3>,
                <p key="p" style={{ margin: 0, color: '#334155', fontSize: 14, lineHeight: 1.6 }}>{state.error}</p>,
                <div key="a" style={{ display: 'flex', justifyContent: 'flex-end' }}><button type="button" ref={firstBtn} style={btn('primary')} onClick={onCancel}>확인</button></div>];
    } else if (d && !d.erp_linked && d.erp_known === false) {
        body = [<h3 key="t" style={{ margin: 0, fontSize: 18 }}>지금은 지울 수 없어요</h3>,
                <p key="p" style={{ margin: 0, color: '#334155', fontSize: 14, lineHeight: 1.6 }}>전산과 연결된 {label}인지 지금 확인하지 못했어요. 연결된 {label}를 모르고 지우지 않도록, 잠시 후 다시 눌러 주세요.</p>,
                <div key="a" style={{ display: 'flex', justifyContent: 'flex-end' }}><button type="button" ref={firstBtn} style={btn('primary')} onClick={onCancel}>확인</button></div>];
    } else if (d && d.erp_linked) {
        body = [<div key="i" aria-hidden="true" style={{ fontSize: 28, lineHeight: 1 }}>🔒</div>,
                <h3 key="t" style={{ margin: 0, fontSize: 18 }}>전산과 연결된 {label}{label === '업체' ? '라' : '이라'} 지울 수 없어요</h3>,
                <p key="p" style={{ margin: 0, color: '#334155', fontSize: 14, lineHeight: 1.6 }}>'{name}'은(는) 전산 광고주 화면에 보고서가 이어져 있어요. 지우면 그 보고서가 사라지고 연결이 끊겨요.</p>,
                <p key="p2" style={{ margin: 0, color: '#334155', fontSize: 14, lineHeight: 1.6 }}>정말 지워야 하면 전산에서 로직분석 연결을 먼저 끊은 뒤 다시 눌러 주세요.</p>,
                <div key="a" style={{ display: 'flex', justifyContent: 'flex-end' }}><button type="button" ref={firstBtn} style={btn('primary')} onClick={onCancel}>확인</button></div>];
    } else if (d) {
        var n = function(v, unit) { return (v === null || v === undefined) ? '확인 못함' : v + unit; };   // 조회 실패는 0건과 다르다
        var cnt = [].concat(row('보고서', n(d.reports, '건')), row('키워드 분석', n(d.analyses, '건')), row('순위 기록', n(d.rank_days, '일')));
        if (d.competitors) cnt = cnt.concat(row('붙인 경쟁사', d.competitors + '곳'));
        body = [<h3 key="t" style={{ margin: 0, fontSize: 18 }}>'{name}' {label}을(를) 삭제할까요?</h3>,
                <p key="p" style={{ margin: 0, color: '#334155', fontSize: 14 }}>아래 기록이 함께 지워지고, 되돌릴 수 없어요.{d.competitors ? ' 붙인 경쟁사의 기록도 함께 세었어요.' : ''}</p>,
                <div key="c" style={{ display: 'grid', gridTemplateColumns: '1fr auto', gap: '4px 16px', background: '#f8fafc', border: '1px solid #e2e8f0', borderRadius: 10, padding: '10px 14px', fontSize: 14 }}>{cnt}</div>,
                <div key="a" style={{ display: 'flex', justifyContent: 'flex-end', gap: 8, flexWrap: 'wrap' }}>
                    <button type="button" ref={firstBtn} style={btn()} onClick={onCancel} disabled={state.deleting}>취소</button>
                    <button type="button" style={btn('danger')} onClick={onConfirm} disabled={state.deleting}>
                        {state.deleting ? '삭제하는 중…' : (typeof d.reports === 'number' && d.reports > 0 ? '보고서 ' + d.reports + '건과 함께 삭제' : label + ' 삭제')}
                    </button>
                </div>];
    }
    return (
        <div onClick={function(e) { if (e.target === e.currentTarget) onCancel(); }}
             style={{ position: 'fixed', inset: 0, background: 'rgba(15,23,42,0.45)', display: 'flex', alignItems: 'center', justifyContent: 'center', padding: 16, zIndex: 1000 }}>
            <div role="dialog" aria-modal="true" aria-label={label + ' 삭제'}
                 style={{ background: '#fff', borderRadius: 14, maxWidth: 440, width: '100%', padding: 22, boxShadow: '0 20px 50px rgba(15,23,42,0.25)', display: 'flex', flexDirection: 'column', gap: 12 }}>
                {body}
            </div>
        </div>
    );
};

/* ==================== 분석 실행 폼 ==================== */
window.AnalysisForm = function AnalysisForm({ client, onAnalyze, analyzing, message }) {
    const [keyword, setKeyword] = React.useState('');
    const [productUrl, setProductUrl] = React.useState('');

    React.useEffect(function() {
        if (client && client.main_keywords) {
            var first = client.main_keywords.split(',')[0].trim();
            if (first) setKeyword(first);
        }
        if (client && client.naver_store_url) {
            // 스마트스토어 URL에서 추적 파라미터 제거
            var url = client.naver_store_url;
            try {
                var u = new URL(url);
                if (u.hostname.indexOf('smartstore.naver.com') !== -1) {
                    url = u.origin + u.pathname;
                }
            } catch(e) {}
            setProductUrl(url);
        }
    }, [client]);

    return (
        <div className="card" style={{ padding: 16, marginBottom: 16 }}>
            <div style={{ fontSize: 15, fontWeight: 600, marginBottom: 12 }}>새 분석 실행</div>
            <div style={{ display: 'flex', gap: 10, alignItems: 'flex-end', flexWrap: 'wrap' }}>
                <div style={{ flex: 1, minWidth: 150 }}>
                    <label style={{ fontSize: 12, color: '#64748b', display: 'block', marginBottom: 4 }}>키워드</label>
                    <input className="form-input" value={keyword} onChange={function(e) { setKeyword(e.target.value); }}
                        placeholder="분석할 키워드" style={{ width: '100%' }} />
                </div>
                <div style={{ flex: 1.5, minWidth: 200 }}>
                    <label style={{ fontSize: 12, color: '#64748b', display: 'block', marginBottom: 4 }}>상품 URL (선택)</label>
                    <input className="form-input" value={productUrl} onChange={function(e) { setProductUrl(e.target.value); }}
                        placeholder="https://smartstore.naver.com/..." style={{ width: '100%' }} />
                </div>
                <button className="btn btn-primary" onClick={function() { onAnalyze(keyword, productUrl); }}
                    disabled={analyzing || !keyword} style={{ whiteSpace: 'nowrap' }}>
                    {analyzing ? '분석 중...' : '분석 실행'}
                </button>
            </div>
            {message && <div style={{ marginTop: 10, fontSize: 13, color: '#16a34a' }}>{message}</div>}
        </div>
    );
};

/* ==================== 분석 결과 뷰 ==================== */
window.AnalysisResultView = function AnalysisResultView({ keyword, data, rankHistory, onExport, hideHeader }) {
    function fmt(n) { return n != null ? Number(n).toLocaleString('ko-KR') : '-'; }

    return (
        <div>
            {/* 요약 카드 */}
            {data.summaryCards && (
                <div className="card" style={{ padding: 20, marginBottom: 16 }}>
                    {!hideHeader && (
                        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 16 }}>
                            <div style={{ fontSize: 16, fontWeight: 700 }}>{keyword} 분석 결과</div>
                            {onExport && <button className="btn btn-primary" onClick={onExport} style={{ fontSize: 13, padding: '6px 14px' }}>HTML 보고서</button>}
                        </div>
                    )}
                    <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap' }}>
                        <div style={{ flex: 1, minWidth: 120, background: '#f0f9ff', borderRadius: 10, padding: 16, textAlign: 'center' }}>
                            <div style={{ fontSize: 12, color: '#64748b' }}>월간 검색량</div>
                            <div style={{ fontSize: 24, fontWeight: 700, color: '#0f172a' }}>{fmt(data.summaryCards.totalVolume)}</div>
                        </div>
                        <div style={{ flex: 1, minWidth: 120, background: '#f0fdf4', borderRadius: 10, padding: 16, textAlign: 'center' }}>
                            <div style={{ fontSize: 12, color: '#64748b' }}>상품 수</div>
                            <div style={{ fontSize: 24, fontWeight: 700, color: '#0f172a' }}>{fmt(data.summaryCards.productCount)}</div>
                        </div>
                        <div style={{ flex: 1, minWidth: 120, background: '#faf5ff', borderRadius: 10, padding: 16, textAlign: 'center' }}>
                            <div style={{ fontSize: 12, color: '#64748b' }}>경쟁강도</div>
                            <div style={{ fontSize: 24, fontWeight: 700, color: data.competitionIndex ? data.competitionIndex.compColor : '#0f172a' }}>{data.summaryCards.compLevel}</div>
                        </div>
                    </div>
                </div>
            )}

            {/* 경쟁강도 상세 */}
            {data.competitionIndex && (
                <div className="card" style={{ padding: 16, marginBottom: 16 }}>
                    <div style={{ fontSize: 15, fontWeight: 600, marginBottom: 10 }}>경쟁강도 분석</div>
                    <div style={{ display: 'flex', gap: 20, flexWrap: 'wrap', fontSize: 14 }}>
                        <div><span style={{ color: '#64748b' }}>경쟁지수:</span> <strong style={{ color: data.competitionIndex.compColor }}>{data.competitionIndex.compIndex}</strong></div>
                        <div><span style={{ color: '#64748b' }}>상품 수:</span> <strong>{fmt(data.competitionIndex.productCount)}</strong></div>
                        <div><span style={{ color: '#64748b' }}>검색량:</span> <strong>{fmt(data.competitionIndex.searchVolume)}</strong></div>
                    </div>
                </div>
            )}

            {/* 시장 규모 */}
            {data.marketRevenue && (
                <div className="card" style={{ padding: 16, marginBottom: 16 }}>
                    <div style={{ fontSize: 15, fontWeight: 600, marginBottom: 10 }}>시장 규모</div>
                    <div style={{ display: 'flex', gap: 20, flexWrap: 'wrap', fontSize: 14 }}>
                        <div><span style={{ color: '#64748b' }}>평균 가격:</span> <strong>{fmt(data.marketRevenue.avgPrice)}원</strong></div>
                        <div><span style={{ color: '#64748b' }}>예상 월 시장:</span> <strong>{fmt(data.marketRevenue.estimatedMonthly)}원</strong></div>
                    </div>
                </div>
            )}

            {/* 광고 경쟁 정보 */}
            {data.advertiserInfo && (
                <div className="card" style={{ padding: 16, marginBottom: 16 }}>
                    <div style={{ fontSize: 15, fontWeight: 600, marginBottom: 10 }}>광고 경쟁 정보</div>
                    <div style={{ display: 'flex', gap: 20, flexWrap: 'wrap', fontSize: 14 }}>
                        <div><span style={{ color: '#64748b' }}>광고 경쟁강도:</span> <strong>{data.advertiserInfo.compIdx}</strong></div>
                        <div><span style={{ color: '#64748b' }} title="네이버 검색광고(파워링크) 기준 — 이 키워드 검색 시 통합검색 상단에 붙는 광고 평균 개수. 쇼핑검색 순위와는 다른 지표입니다.">평균 광고 개수 ⓘ:</span> <strong>{data.advertiserInfo.adDepth ? data.advertiserInfo.adDepth + '개' : '데이터 없음'}</strong></div>
                        <div><span style={{ color: '#64748b' }}>PC 클릭:</span> <strong>{data.advertiserInfo.pcClicks}회</strong></div>
                        <div><span style={{ color: '#64748b' }}>모바일 클릭:</span> <strong>{data.advertiserInfo.mobileClicks}회</strong></div>
                    </div>
                </div>
            )}

            {/* 순위 추적 이력 (hideHeader가 아닌 경우만) */}
            {!hideHeader && rankHistory && rankHistory.length > 0 && (
                <div className="card" style={{ padding: 16, marginBottom: 16 }}>
                    <div style={{ fontSize: 15, fontWeight: 600, marginBottom: 10 }}>순위 추적 이력 ({rankHistory.length}건)</div>
                    <div className="table-wrap">
                        <table>
                            <thead><tr><th>날짜</th><th>순위</th><th>유형</th></tr></thead>
                            <tbody>
                                {rankHistory.slice().reverse().map(function(r, i) {
                                    return (
                                        <tr key={i}>
                                            <td>{(r.checked_at || '').slice(0, 16)}</td>
                                            <td style={{ fontWeight: 700, color: isOutageRow(r) ? '#94a3b8' : undefined, fontStyle: isOutageRow(r) ? 'italic' : undefined }}>{rankCellLabel(r)}</td>
                                            <td>{r.check_type === 'manual' ? '수동' : '자동'}</td>
                                        </tr>
                                    );
                                })}
                            </tbody>
                        </table>
                    </div>
                </div>
            )}
        </div>
    );
};
