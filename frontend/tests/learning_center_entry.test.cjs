/* Existing store insights stay local; ad assets use the existing authorized Naver entry. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const test = require('node:test');

const frontend = path.join(__dirname, '..');
const source = fs.readFileSync(path.join(frontend, 'js/components/LearningCenterPage.jsx'), 'utf8');

function harness(role, code = source) {
    const states = [], effects = [], calls = [];
    let cursor = 0;
    const insights = { performance: { analysisDays: 8 } };
    const client = { id: 42, name: '별도 업체', main_keywords: '기존 키워드' };
    const context = {
        window: { AiInsightsView: function AiInsightsView() {}, scrollTo() {} },
        sessionStorage: { getItem() { throw new Error('token access'); } },
        api: { get(route) {
            calls.push(route);
            return Promise.resolve({ success: true, data: route === '/cd/my-clients' ? [client] : insights });
        } },
        React: {
            useState(initial) {
                const index = cursor++;
                if (!(index in states)) states[index] = initial;
                return [states[index], value => { states[index] = value; }];
            },
            useEffect(effect) { effects.push(effect); },
            useCallback(callback) { return callback; },
            createElement(type, props, ...children) { return { type, props: props || {}, children: children.flat() }; }
        }
    };
    vm.runInNewContext(code, context);
    return {
        calls, insights, client, context,
        render() { cursor = 0; return context.window.LearningCenterPage({ currentUser: role ? { role } : null }); },
        loadClients() { return effects[0](); }
    };
}

function nodes(tree, predicate) {
    if (!tree || typeof tree !== 'object') return [];
    return (predicate(tree) ? [tree] : []).concat((tree.children || []).flatMap(child => nodes(child, predicate)));
}

test('operators use the published Naver host with no account guess or token', () => {
    for (const role of ['manager', 'admin', 'superadmin']) {
        const tree = harness(role).render();
        const links = nodes(tree, node => node.type === 'a' && node.props.href.includes('/naver/'));
        assert.equal(links.length, 1, role);
        assert.equal(links[0].props.href, 'https://dashboard.metainc.co.kr/naver/automation?tab=learning');
        assert.equal(links[0].props.referrerPolicy, 'no-referrer');
        assert.equal(links[0].props.target, undefined);
    }
});

test('viewer and absent user do not get an advertising management entry', () => {
    for (const role of ['viewer', null]) {
        const tree = harness(role).render();
        assert.equal(nodes(tree, node => node.type === 'a' && node.props.href.includes('/naver/')).length, 0);
    }
});

test('existing client list and store-insight endpoint and renderer remain in use', async () => {
    const app = harness('manager');
    app.render();
    app.loadClients();
    await Promise.resolve();
    const clientButton = nodes(app.render(), node => node.type === 'button' && node.props.key === app.client.id)[0];
    assert.ok(clientButton);
    clientButton.props.onClick();
    await Promise.resolve();
    const views = nodes(app.render(), node => node.type === app.context.window.AiInsightsView);
    assert.equal(views.length, 1);
    assert.equal(views[0].props.aiInsights, app.insights);
    assert.deepEqual(app.calls, ['/cd/my-clients', '/cd/42/ai-insights']);
});

test('the screen does not claim that AI learned by itself', () => {
    const view = fs.readFileSync(path.join(frontend, 'js/components/AiInsightsView.jsx'), 'utf8');
    for (const claim of ['자기학습한', 'AI가 학습한', 'AI가 자동으로 학습']) {
        assert.ok(!source.includes(claim), claim);
        assert.ok(!view.includes(claim), claim);
    }
    assert.ok(source.includes('AI가 새로 학습한 결과가 아니며'));
});
