/* 회귀 — 삭제 화면의 실패 알림이 두 개 뜨던 것(2026-11-29)
 *
 * 고친 것: 공통 응답 처리(utils.js _handleResponse · _handleNetworkError)가 403 · 5xx · 연결 오류 때 스스로 빨간 알림을
 *   띄우고, 삭제 확인 창 · 경쟁사 칸 ✕ 도 자기 알림(이유)을 또 띄워 두 개가 됐다.
 * 지키는 것:
 *   ① api.get · api.del 에 { quiet: true } 를 주면 403 · 5xx · 연결 오류의 공통 알림을 띄우지 않는다(부른 화면이 한 번만 띄운다).
 *   ② quiet 를 안 주면 종전 그대로(다른 화면 무변경) · post · put 도 그대로.
 *   ③ 세션 만료(401 → 다시 로그인)는 quiet 여도 알림을 띄우고, 응답에 notified 를 붙여 화면이 겹쳐 띄우지 않게 한다.
 *   ④ 실패 응답의 이유(detail)는 quiet 여도 그대로 돌아온다.
 *   ⑤ 삭제 확인 창(미리보기 · 삭제)과 경쟁사 칸 ✕ 가 quiet 로 부른다.
 * 실행: node frontend/tests/api-quiet.test.cjs   (의존성 없음 · 네트워크 0)
 */
const fs = require('fs'), vm = require('vm');
let passed = 0, failed = 0;
function ok(cond, msg) { if (cond) passed++; else { failed++; console.log('  ✗ ' + msg); } }

const store = { logic_token: 'tok' };
let next = null;               // 다음 fetch 가 돌려줄 것: { status, body } 또는 'net'
const el = () => ({ style: {}, appendChild() {}, removeChild() {}, parentNode: null });
const ctx = {
  window: {},
  document: { createElement: el, body: { appendChild() {} } },
  sessionStorage: { getItem: k => store[k] || null, removeItem: k => { delete store[k]; }, setItem: (k, v) => { store[k] = v; } },
  location: { reload() {} },
  setTimeout: () => 0, requestAnimationFrame: () => 0,
  fetch: (url, opt) => {
    const n = next;
    if (n === 'net') return Promise.reject(new TypeError('Failed to fetch'));
    return Promise.resolve({ ok: n.status < 400, status: n.status, url: '/api' + url,
                             json: () => Promise.resolve(JSON.parse(JSON.stringify(n.body))) });
  },
  JSON, String, Object, Array, Math, Promise, TypeError, RegExp, Number, Date, console,
};
vm.createContext(ctx);
vm.runInContext(fs.readFileSync('frontend/js/utils.js', 'utf8'), ctx, { filename: 'utils.js' });
let toasts = [];
ctx.toast = { error: m => toasts.push(m), success() {}, warn() {}, info() {} };

async function call(fn, n) {
  next = n; toasts = []; store.logic_token = 'tok'; ctx._isAuthRedirecting = false;
  try { return { res: await fn(), toasts: toasts.slice() }; }
  catch (e) { return { err: e, toasts: toasts.slice() }; }
}

(async () => {
  const api = vm.runInContext('api', ctx);
  const d403 = { status: 403, body: { detail: '해당 업체에 대한 접근 권한이 없습니다.' } };
  const d500 = { status: 500, body: { detail: 'Internal Server Error' } };
  const d409 = { status: 409, body: { detail: '전산과 연결된 업체라 지울 수 없어요.' } };

  let r = await call(() => api.del('/cd/1'), d403);
  ok(r.toasts.length === 1 && r.res.success === false, `quiet 없음 · 403 — 공통 알림 1번(종전 그대로): ${r.toasts}`);
  r = await call(() => api.del('/cd/1', { quiet: true }), d403);
  ok(r.toasts.length === 0 && r.res.detail === '해당 업체에 대한 접근 권한이 없습니다.', `quiet · 403 — 공통 알림 없음 · 이유는 그대로: ${r.toasts} ${r.res && r.res.detail}`);
  r = await call(() => api.del('/cd/1'), d500);
  ok(r.toasts.length === 1, `quiet 없음 · 500 — 공통 알림 1번: ${r.toasts}`);
  r = await call(() => api.del('/cd/1', { quiet: true }), d500);
  ok(r.toasts.length === 0 && r.res.success === false, `quiet · 500 — 공통 알림 없음: ${r.toasts}`);
  r = await call(() => api.del('/cd/1', { quiet: true }), d409);
  ok(r.toasts.length === 0 && r.res.detail.startsWith('전산과 연결된'), `quiet · 409 — 알림 없음 · 이유 그대로`);
  r = await call(() => api.del('/cd/1'), 'net');
  ok(r.err && r.toasts.length === 1, `quiet 없음 · 연결 오류 — 공통 알림 1번 · 거절: ${r.toasts}`);
  r = await call(() => api.del('/cd/1', { quiet: true }), 'net');
  ok(r.err && r.toasts.length === 0, `quiet · 연결 오류 — 공통 알림 없음 · 거절은 그대로(화면 catch 가 한 번 띄움): ${r.toasts}`);
  r = await call(() => api.get('/cd/1/delete-preview', { quiet: true }), d403);
  ok(r.toasts.length === 0 && r.res.success === false, `api.get quiet · 403 — 공통 알림 없음`);
  r = await call(() => api.get('/cd/1/delete-preview'), d403);
  ok(r.toasts.length === 1, `api.get quiet 없음 · 403 — 종전 그대로`);
  r = await call(() => api.put('/clients/1', {}), d403);
  ok(r.toasts.length === 1, `api.put · 403 — 종전 그대로(이번 변경 밖)`);
  r = await call(() => api.post('/x', {}), d500);
  ok(r.toasts.length === 1, `api.post · 500 — 종전 그대로(이번 변경 밖)`);
  r = await call(() => api.del('/cd/1', { quiet: true }), { status: 401, body: { detail: 'x' } });
  ok(r.toasts.length === 1 && r.res.notified === true && r.res.success === false, `quiet · 401(세션 만료) — 다시 로그인 알림은 띄우고 notified 표시: ${r.toasts} ${JSON.stringify(r.res)}`);
  // 겹친 401 — 앞 401 이 토큰을 지우고 다시 로그인으로 가는 중일 때, 뒤이어 온 quiet 401 은 알림 없이 notified(교차검증 반영)
  next = { status: 401, body: { detail: '인증 토큰이 만료되었습니다.' } }; toasts = []; store.logic_token = 'tok'; ctx._isAuthRedirecting = false;
  const r1 = await api.get('/x');
  const r2 = await api.del('/cd/1', { quiet: true });
  ok(toasts.length === 1 && r1.notified === true && r2.notified === true && r2.success === false,
     `겹친 401 — 다시 로그인 알림 1번뿐 · 뒤 quiet 401 도 notified: ${toasts} ${JSON.stringify(r2)}`);
  next = { status: 401, body: { detail: '인증 토큰이 만료되었습니다.' } }; toasts = [];
  const r3 = await api.get('/y');
  ok(toasts.length === 0 && !r3.notified && r3.detail === '인증 토큰이 만료되었습니다.', `겹친 401 — quiet 없는 호출은 종전 그대로(서버 응답): ${JSON.stringify(r3)}`);
  r = await call(() => api.del('/cd/1', { quiet: true }), { status: 200, body: { success: true } });
  ok(r.toasts.length === 0 && r.res.success === true, `quiet · 200 — 성공 그대로`);

  const cd = fs.readFileSync('frontend/js/components/ClientDashboard.jsx', 'utf8');
  const cc = fs.readFileSync('frontend/js/components/CompetitorCompareSection.jsx', 'utf8');
  ok(cd.includes("'/delete-preview', { quiet: true })") && cd.includes("api.del('/cd/' + d.client.id, { quiet: true })"),
     '삭제 확인 창 — 미리보기 · 삭제 모두 quiet(이유는 창 안에 한 번)');
  const h = cc.slice(cc.indexOf('var handleDeleteCompetitor'), cc.indexOf('/* ── 비교 계산'));
  ok(h.includes("api.del('/cd/' + cid, { quiet: true })") && h.includes('if (!(res && res.notified))') && !h.includes("toast.error('삭제 실패')"),
     '경쟁사 칸 ✕ — quiet · 세션 만료는 겹쳐 띄우지 않음 · 연결 오류 문구는 무슨 일 + 할 일');

  console.log(`api_quiet: ${passed} passed, ${failed} failed`);
  process.exit(failed ? 1 : 0);
})();
