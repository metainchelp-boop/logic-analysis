"""Synthetic only: no Docker daemon, app HTTP, database connection, or real logs."""
import importlib.util
import json
from pathlib import Path
import sys
import unittest

SPEC = importlib.util.spec_from_file_location('send_status', Path(__file__).parents[1] / 'naver_send_status.py')
D = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(D)
CANARY = 'SECRET_SYNTHETIC_CREDENTIAL'
PID = '918273645'
CID = 'c' * 64
START = '2026-12-16T00:37:07.123456789Z'
T = '2026-12-16T0%d:%02d:00.000000001Z'


def tick(hour, minute=0):
    return T % (hour, minute)


def line(message, at=None):
    return ((at or tick(1)) + ' ' + message + '\n').encode()


def monthly(last='DONE', pending=0, wait='없음', month='2026-11'):
    return ('INFO naver_runtime.scheduler 월간 숫자 현황: %s · 반영 141 · 대기 %d · 광고주 없음 2 · 거절 0 · 밀려남 0 · '
            '포기 0 · 범위 오류 0 · 낼 것 없음 3 · 처음 본 시각 0 · 가장 오래된 대기 %s · 표 불일치 아니오 · '
            '키 거절 아니오 · 단계 오류 아니오 · 직전 회차 %s' % (month, pending, wait, last))


def running(last='BUDGET', idle=0):
    return ('INFO naver_runtime.scheduler 진행분 현황: 2026-12 · 반영 0 · 대기 0 · 광고주 없음 0 · 거절 0 · '
            '보낼 것 없음 %d · 직전 회차 %s' % (idle, last))


def product(last='DONE', applied=0, idle=0):
    return ('INFO naver_runtime.scheduler 상품 자료 현황: 반영 %d · 대기 1 · 광고주 없음 2 · 거절 0 · 보낼 것 없음 %d · '
            '철회 완료 0 · 직전 회차 %s' % (applied, idle, last))


def inspected(**overrides):
    value = dict(id=CID, image=D.IMAGE, running=True, paused=False, restarting=False, started_at=START,
        restart_count=0, source=D.SOURCE, switch=[D.SWITCH + '=true', None],
        product_switch=[D.PRODUCT_SWITCH + '=true', None])
    value.update(overrides)
    return json.dumps(value).encode()


class Fake:
    """Stands in for the docker CLI at argv level."""
    def __init__(self, logs=(), err=(), ps=None, states=None, code=0):
        self.calls, self.logs, self.err, self.ps, self.code = [], list(logs), list(err), ps, code
        self.states = list(states or [])

    def runner(self, argv, limit, timeout):
        self.calls.append(argv)
        assert argv[:5] == ['/usr/bin/docker', '--host', 'unix:///var/run/docker.sock', '--config', '/x']
        if argv[5] == 'ps':
            return (self.ps if self.ps is not None else CID.encode() + b'\n'), 0
        if argv[5] == 'inspect':
            return (self.states.pop(0) if self.states else inspected()), 0
        raise AssertionError(argv)

    def streamer(self, argv, on_out, on_err, limit, timeout):
        self.calls.append(argv)
        assert argv[5:] == ['logs', '--since', START, '--timestamps', CID]
        assert limit == D.MAX_LOG and timeout == D.LOG_SECONDS
        for block in self.logs:
            on_out(block)
        for block in self.err:
            on_err(block)
        return self.code


def run(fake):
    result = D.diagnose(D.Docker('/x', runner=fake.runner, streamer=fake.streamer))
    D.validate_report(result)
    return result


class ProjectionTest(unittest.TestCase):
    def test_status_lines_become_counts_only(self):
        fake = Fake(err=[
            line(monthly('BUDGET', pending=4, wait='2시간'), tick(1)),
            line(monthly('DONE'), tick(2)),
            line(running('BUDGET'), tick(2, 1)),
            line(running('DONE', idle=3), tick(3)),
            line('INFO naver_engine.running_send 진행분 전송: 가망 %s · 2026-12 · stored' % PID, tick(3, 1)),
            line('INFO naver_engine.running_send 진행분 전송: 가망 %s · 2026-12 · status-409' % PID, tick(3, 2)),
            line('INFO naver_engine.monthly_send 월간 숫자 전송: 가망 %s · 2026-11 · 7 · duplicate' % PID, tick(3, 3)),
            line('INFO naver_engine.monthly_send 월간 숫자 사본: 가망 %s · 2026-11 · %s' % (PID, CANARY), tick(3, 4)),
            line('INFO naver_engine.collect 수집 %s' % CANARY, tick(3, 5)),
            line('WARNING naver_secret_%s 아무 말' % PID, tick(3, 6)),
        ])
        result = run(fake)
        self.assertEqual(result['status'], 'observed')
        body = json.dumps(result, ensure_ascii=False)
        self.assertNotIn(PID, body); self.assertNotIn(CANARY, body)
        logs = result['logs']
        self.assertEqual(logs['monthly_status']['by_last'], {'BUDGET': 1, 'DONE': 1})
        first = logs['monthly_status']['recent'][0]
        self.assertEqual((first['month'], first['applied'], first['pending'], first['oldest_wait_hours'], first['last']),
                         ('2026-11', 141, 4, 2, 'BUDGET'))
        self.assertEqual(logs['running_status']['by_last'], {'BUDGET': 1, 'DONE': 1})
        self.assertEqual(logs['running_status']['recent'][-1]['idle'], 3)
        self.assertEqual(logs['running_sends'], {'codes': {'stored': 1, 'status-4xx': 1}, 'months': {'2026-12': 2}})
        self.assertEqual(logs['monthly_sends']['codes'], {'duplicate': 1})
        self.assertEqual(logs['monthly_copies'], 1)
        self.assertEqual(logs['entries_inspected'], 10); self.assertEqual(logs['ignored_entries'], 2)
        # Only the product's own logger names are kept; anything else folds into 'other'.
        self.assertEqual(logs['loggers'], {'INFO naver_runtime.scheduler': 4, 'INFO naver_engine.running_send': 2,
                                           'INFO naver_engine.monthly_send': 2, 'other': 2})
        self.assertEqual(result['container']['monthly_switch'], 'on')
        self.assertTrue(result['container']['source_matches'])

    def test_failure_lines_use_fixed_words(self):
        fake = Fake(err=[
            line('ERROR naver_runtime.scheduler 진행분 전송 쉼: 전산이 진행분을 잇달아 거절했습니다'),
            line('ERROR naver_runtime.scheduler 진행분 전송 실패: StoreBusy'),
            line('ERROR naver_runtime.scheduler 진행분 전송 실패: RunningTableMismatch'),
            line('ERROR naver_runtime.scheduler 진행분 현황을 읽지 못했습니다: RunningTableMismatch'),
            line('ERROR naver_runtime.scheduler 월간 숫자 전송 실패: %s' % CANARY),
            line('ERROR naver_runtime.scheduler 예약 작업 실패: monthly OperationalError'),
            line('ERROR naver_runtime.scheduler 예약 작업 실패: %s ValueError' % 'secret_job'),
            line('ERROR naver_runtime 예약 회차 실패: TypeError'),
        ])
        logs = run(fake)['logs']
        self.assertEqual(logs['events']['running_reject_rest']['count'], 1)
        self.assertEqual(logs['events']['running_failed']['kinds'], {'StoreBusy': 1, 'RunningTableMismatch': 1})
        self.assertEqual(logs['events']['running_status_failed']['kinds'], {'RunningTableMismatch': 1})
        self.assertEqual(logs['events']['monthly_failed']['kinds'], {'unrecognized': 1})
        self.assertEqual(logs['jobs']['monthly']['kinds'], {'OperationalError': 1})
        self.assertEqual(logs['jobs']['unrecognized']['kinds'], {'ValueError': 1})
        self.assertEqual(logs['events']['job_failed']['count'], 2)
        self.assertEqual(logs['events']['cycle_failed']['kinds'], {'TypeError': 1})
        self.assertNotIn(CANARY, json.dumps(logs)); self.assertNotIn('secret_job', json.dumps(logs))

    def test_blank_and_unknown_codes(self):
        fake = Fake(err=[
            line('INFO naver_runtime.scheduler 월간 숫자 현황: 집계 없음(송신 멈춤) · 표 불일치 예 · 키 거절 아니오 · '
                 '단계 오류 아니오 · 직전 회차 FAILED'),
            line(monthly('SOMETHING_NEW')),
            line(running('ZZZ')),
            line('INFO naver_engine.running_send 진행분 전송: 가망 1 · 2026-12 · %s' % CANARY),
        ])
        logs = run(fake)['logs']
        self.assertEqual(logs['monthly_status']['by_last'], {'FAILED': 1, 'unrecognized': 1})
        self.assertEqual(logs['monthly_status']['blank']['count'], 1)
        self.assertEqual(logs['running_status']['by_last'], {'unrecognized': 1})
        self.assertEqual(logs['running_sends']['codes'], {'unrecognized': 1})

    def test_chunk_boundaries_overlong_and_bad_lines(self):
        blob = line(running('DONE')) + b'garbage line\n' + line('x' * (D.MAX_LINE + 10)) + b'\xff\xfe\n' + line(monthly())
        fake = Fake(logs=[blob[i:i + 7] for i in range(0, len(blob), 7)])
        logs = run(fake)['logs']
        self.assertEqual(logs['entries_inspected'], 5)
        self.assertEqual(logs['overlong_entries'], 1)
        self.assertEqual((logs['ignored_entries'], logs['undated_entries']), (2, 2))
        self.assertEqual((logs['running_status']['count'], logs['monthly_status']['count']), (1, 1))

    def test_recent_rows_are_newest_ten_in_time_order(self):
        fake = Fake(err=[line(running('BUDGET'), tick(h % 10, h)) for h in range(25)])
        status = run(fake)['logs']['running_status']
        self.assertEqual(status['count'], 25); self.assertEqual(len(status['recent']), D.MAX_RECENT)
        times = [r['at'] for r in status['recent']]
        self.assertEqual(times, sorted(times))

    def test_no_lines_is_observed_with_empty_counts(self):
        logs = run(Fake())['logs']
        self.assertEqual((logs['entries_inspected'], logs['first_at'], logs['monthly_status']['count']), (0, None, 0))


class ProductTest(unittest.TestCase):
    def test_product_status_and_sends_become_counts_only(self):
        fake = Fake(err=[
            line(product('BUDGET', applied=0, idle=5), tick(1)),
            line(product('DONE', applied=7, idle=3), tick(2)),
            line('INFO naver_engine.ad_product_send 상품 자료 전송: 가망 %s · copy · stored' % PID, tick(2, 1)),
            line('INFO naver_engine.ad_product_send 상품 자료 전송: 가망 %s · copy · no-client' % PID, tick(2, 2)),
            line('INFO naver_engine.ad_product_send 상품 자료 전송: 가망 %s · withdraw · status-422' % PID, tick(2, 3)),
            line('INFO naver_engine.ad_product_send 상품 자료 전송: 가망 %s · move · %s' % (PID, CANARY), tick(2, 4)),
            # a kind longer than the product's words is not this product's line — ignored, never echoed
            line('INFO naver_engine.ad_product_send 상품 자료 전송: 가망 %s · %s · stored' % (PID, CANARY), tick(2, 5)),
        ])
        result = run(fake)
        body = json.dumps(result, ensure_ascii=False)
        self.assertNotIn(PID, body); self.assertNotIn(CANARY, body)
        logs = result['logs']
        status = logs['product_status']
        self.assertEqual((status['count'], status['by_last']), (2, {'BUDGET': 1, 'DONE': 1}))
        self.assertEqual(status['recent'][-1], dict(at=status['recent'][-1]['at'], applied=7, pending=1, no_client=2,
                                                    rejected=0, idle=3, withdrawn=0, last='DONE'))
        self.assertNotIn('month', status['recent'][0])
        self.assertEqual(logs['product_sends'], {'codes': {'stored': 1, 'no-client': 1, 'status-4xx': 1, 'unrecognized': 1},
                                                 'kinds': {'copy': 2, 'withdraw': 1, 'unrecognized': 1}})
        self.assertEqual(logs['loggers'], {'INFO naver_runtime.scheduler': 2, 'INFO naver_engine.ad_product_send': 5})
        self.assertEqual((logs['ignored_entries'], logs['running_status']['count'], logs['monthly_status']['count']),
                         (1, 0, 0))

    def test_product_unknown_last_code_and_month_shaped_lines_are_not_product(self):
        fake = Fake(err=[
            line(product('SOMETHING_NEW')),
            # a product status with a month (an older or different template) is not this product's line
            line('INFO naver_runtime.scheduler 상품 자료 현황: 2026-12 · 반영 1 · 대기 0 · 광고주 없음 0 · 거절 0 · '
                 '보낼 것 없음 0 · 철회 완료 0 · 직전 회차 DONE'),
            line('INFO naver_engine.ad_product_send 상품 자료 전송: 가망 %s · copy' % PID),
        ])
        logs = run(fake)['logs']
        self.assertEqual(logs['product_status']['by_last'], {'unrecognized': 1})
        self.assertEqual(logs['product_sends'], {'codes': {}, 'kinds': {}})
        self.assertEqual(logs['ignored_entries'], 2)

    def test_possibility_numbers_are_read_up_to_the_engines_fifteen_digits_and_never_echoed(self):
        # monthly_send.MAX_POSSIBILITY_ID = 999_999_999_999_999 · logged with %s (no sign · no leading zero)
        counted = ('123456789012', '1234567890123', '999999999999999')
        refused = ('1000000000000000', '0123', '-5')
        lines = []
        for number in counted + refused:
            for kind in ('copy', 'withdraw'):
                lines.append(line('INFO naver_engine.ad_product_send 상품 자료 전송: 가망 %s · %s · stored' % (number, kind)))
            lines.append(line('INFO naver_engine.running_send 진행분 전송: 가망 %s · 2026-12 · stored' % number))
            lines.append(line('INFO naver_engine.monthly_send 월간 숫자 전송: 가망 %s · 2026-11 · 7 · stored' % number))
            lines.append(line('INFO naver_engine.monthly_send 월간 숫자 사본: 가망 %s · 2026-11 · x' % number))
        result = run(Fake(err=lines))
        logs = result['logs']
        self.assertEqual(logs['product_sends'], {'codes': {'stored': 6}, 'kinds': {'copy': 3, 'withdraw': 3}})
        self.assertEqual(logs['running_sends']['codes'], {'stored': 3})
        self.assertEqual(logs['monthly_sends']['codes'], {'stored': 3})
        self.assertEqual(logs['monthly_copies'], 3)
        self.assertEqual(logs['ignored_entries'], 5 * len(refused))
        body = json.dumps(result)
        for number in counted + refused:
            self.assertNotIn(number, body)

    def test_product_failure_lines_use_fixed_words(self):
        fake = Fake(err=[
            line('ERROR naver_runtime.scheduler 상품 자료 전송 실패: ProductTableMismatch'),
            line('ERROR naver_runtime.scheduler 상품 자료 전송 실패: %s' % CANARY),
            line('ERROR naver_runtime.scheduler 상품 자료 전송 중단: 전산이 키를 거절했습니다'),
            line('ERROR naver_runtime.scheduler 상품 자료 전송 쉼: 전산이 상품 자료를 잇달아 거절했습니다'),
            line('ERROR naver_runtime.scheduler 상품 자료 현황을 읽지 못했습니다: ProductLate'),
            line('ERROR naver_engine.ad_product_send 상품 자료 전송 상태를 적지 못했습니다: ProductReceiptLost'),
        ])
        events = run(fake)['logs']['events']
        self.assertEqual(events['product_failed']['kinds'], {'ProductTableMismatch': 1, 'unrecognized': 1})
        self.assertEqual((events['product_auth_stop']['count'], events['product_reject_rest']['count']), (1, 1))
        self.assertEqual(events['product_status_failed']['kinds'], {'ProductLate': 1})
        self.assertEqual(events['product_record_failed']['kinds'], {'ProductReceiptLost': 1})
        self.assertNotIn(CANARY, json.dumps(events))

    def test_product_switch_word_is_separate_from_monthly(self):
        for entries, word in (([D.PRODUCT_SWITCH + '=true'], 'on'), ([D.PRODUCT_SWITCH + '=false'], 'off'),
                              ([], 'absent'), ([D.PRODUCT_SWITCH + '=' + CANARY], 'invalid'),
                              ([D.PRODUCT_SWITCH + '=1', D.PRODUCT_SWITCH + '=1'], 'duplicate')):
            result = run(Fake(states=[inspected(product_switch=[*entries, None])] * 2))
            self.assertEqual((result['container']['product_switch'], result['container']['monthly_switch']), (word, 'on'))
            self.assertNotIn(CANARY, json.dumps(result))
        # a monthly entry in the product list (or the reverse) is refused, never reported under the other name
        for state in (inspected(product_switch=[D.SWITCH + '=true', None]),
                      inspected(switch=[D.PRODUCT_SWITCH + '=true', None]),
                      inspected(product_switch=['true']), inspected(product_switch=None)):
            result = run(Fake(states=[state]))
            self.assertEqual((result['status'], result['error']), ('failed', 'container_unexpected'))

    def test_product_switch_change_during_read_withholds_everything(self):
        later = inspected(product_switch=[D.PRODUCT_SWITCH + '=false', None])
        result = run(Fake(err=[line(product())], states=[inspected(), later]))
        self.assertEqual((result['status'], result['error'], result['logs']), ('failed', 'container_changed', None))


class ContainerTest(unittest.TestCase):
    def test_wrong_image_or_state_refused_without_logs(self):
        for state in (inspected(image='sha256:' + 'd' * 64), inspected(running=False), inspected(paused=True),
                      inspected(id='e' * 64), inspected(extra=CANARY), b'not json'):
            fake = Fake(states=[state])
            result = run(fake)
            self.assertEqual(result['status'], 'failed')
            self.assertIn(result['error'], ('container_unexpected', 'json_refused'))
            self.assertIsNone(result['logs']); self.assertIsNone(result['container'])
            self.assertFalse(any(argv[5] == 'logs' for argv in fake.calls))

    def test_missing_or_several_containers(self):
        self.assertEqual(run(Fake(ps=b''))['error'], 'container_missing')
        self.assertEqual(run(Fake(ps=(CID + '\n' + 'd' * 64).encode()))['error'], 'container_unexpected')
        self.assertEqual(run(Fake(ps=b'abc'))['error'], 'container_unexpected')

    def test_change_during_read_withholds_everything(self):
        for later in (inspected(restart_count=1), inspected(started_at='2026-12-16T05:00:00Z'),
                      inspected(switch=[D.SWITCH + '=false', None])):
            fake = Fake(err=[line(running())], states=[inspected(), later])
            result = run(fake)
            self.assertEqual((result['status'], result['error'], result['logs']), ('failed', 'container_changed', None))

    def test_docker_logs_failure(self):
        self.assertEqual(run(Fake(code=1))['error'], 'docker_failed')

    def test_switch_words_never_echo_value(self):
        cases = {('true',): 'on', ('ON',): 'on', (' 1 ',): 'on', ('false',): 'off', ('',): 'off', ('0',): 'off',
                 (CANARY,): 'invalid', ('on=extra',): 'invalid', ('true=1',): 'invalid', (): 'absent',
                 ('true', 'true'): 'duplicate'}
        for values, word in cases.items():
            entries = [D.SWITCH + '=' + v for v in values]
            result = run(Fake(states=[inspected(switch=[*entries, None])] * 2))
            self.assertEqual(result['container']['monthly_switch'], word, values)
            self.assertNotIn(CANARY, json.dumps(result))
        for bad in (['OTHER=true', None], [D.SWITCH, None], [1, None], ['true']):
            result = run(Fake(states=[inspected(switch=bad)]))
            self.assertEqual((result['status'], result['error']), ('failed', 'container_unexpected'))

    def test_source_label_mismatch_is_reported_not_refused(self):
        result = run(Fake(states=[inspected(source='')] * 2))
        self.assertEqual((result['status'], result['container']['source_matches']), ('observed', False))

    def test_fixed_argv_and_template(self):
        fake = Fake()
        run(fake)
        ps = fake.calls[0]
        self.assertEqual(ps[5:], ['ps', '--no-trunc', '--filter', 'label=com.docker.compose.project=naver-engine',
            '--filter', 'label=com.docker.compose.service=naver-engine', '--filter', 'status=running', '--format', '{{.ID}}'])
        inspect = fake.calls[1]
        self.assertEqual(inspect[5:9], ['inspect', '--type', 'container', '--format'])
        self.assertEqual(inspect[-1], CID)
        self.assertIn('{{if eq (index $p 0) "NAVER_ENGINE_MONTHLY_ENABLED"}}{{json $e}},{{end}}', inspect[9])
        self.assertIn('"product_switch":[{{range $i, $e := .Config.Env}}{{$p := split $e "="}}'
                      '{{if eq (index $p 0) "NAVER_ENGINE_PRODUCT_SPEND_ENABLED"}}{{json $e}},{{end}}{{end}}null]', inspect[9])
        self.assertNotIn('{{json .Config.Env}}', inspect[9])
        for argv in fake.calls:
            self.assertFalse(set(argv) & {'exec', 'run', 'stop', 'rm', 'restart', 'kill', 'cp'})


class ReportTest(unittest.TestCase):
    def good(self):
        return run(Fake(err=[line(monthly()), line(running()), line(product()),
                             line('INFO naver_engine.ad_product_send 상품 자료 전송: 가망 1 · copy · stored')]))

    def test_validator_refuses_extra_or_leaky_fields(self):
        mutations = [
            lambda r: r.update(extra=1),
            lambda r: r.update(error=CANARY),
            lambda r: r['logs'].update(raw=CANARY),
            lambda r: r['logs']['running_status']['recent'][0].update(possibility=PID),
            lambda r: r['logs']['running_status']['recent'][0].update(month=CANARY),
            lambda r: r['logs']['loggers'].update({CANARY: 1}),
            lambda r: r['logs']['loggers'].update({'INFO naver_secret_name': 1}),
            lambda r: r['logs']['loggers'].update({'other': 99}),
            lambda r: r['logs']['running_sends']['codes'].update({CANARY: 1}),
            lambda r: r['container'].update(monthly_switch='true'),
            lambda r: r['container'].update(image_matches=False),
            lambda r: r.update(database_opened=True),
            lambda r: r['logs']['monthly_status']['by_last'].update(DONE=5),
            lambda r: r['container'].update(product_switch='true'),
            lambda r: r['container'].pop('product_switch'),
            lambda r: r['logs'].pop('product_status'),
            lambda r: r['logs']['product_status']['recent'][0].update(month='2026-12'),
            lambda r: r['logs']['product_status']['recent'][0].update(possibility=PID),
            lambda r: r['logs']['product_status']['by_last'].update(DONE=5),
            lambda r: r['logs']['product_sends']['kinds'].update({CANARY: 1}),
            lambda r: r['logs']['product_sends']['kinds'].update(copy=2),
            lambda r: r['logs']['product_sends'].update(months={'2026-12': 1}),
        ]
        for mutate in mutations:
            value = self.good(); mutate(value)
            with self.assertRaises(D.Refused):
                D.validate_report(value)

    def test_failed_report_never_carries_observations(self):
        value = D.empty_report(); value['error'] = 'docker_failed'
        D.validate_report(value)
        value['logs'] = self.good()['logs']
        with self.assertRaises(D.Refused):
            D.validate_report(value)

    def test_decode_refuses_duplicates_and_constants(self):
        for raw in (b'{"a":1,"a":2}', b'{"a":NaN}', b'[', b'\xff'):
            with self.assertRaises(D.Refused):
                D.decode(raw)

    def test_main_refuses_arguments_and_non_root(self):
        import contextlib, io
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = D.main(['--x'])
        self.assertEqual(code, 2)
        value = D.decode(out.getvalue().strip().encode())
        self.assertEqual(value['error'], 'arguments_refused'); D.validate_report(value)


class ChildTest(unittest.TestCase):
    def test_streams_both_pipes_and_reaps(self):
        out, err = bytearray(), bytearray()
        code = D.run_child([sys.executable, '-I', '-c', 'import sys;print("a"*70000);print("b",file=sys.stderr)'],
                           out.extend, err.extend, 10**6, 10)
        self.assertEqual((code, len(out), bytes(err)), (0, 70001, b'b\n'))

    def test_limit_and_timeout(self):
        with self.assertRaises(D.Refused) as caught:
            D.run_child([sys.executable, '-I', '-c', 'print("a"*200000)'], lambda b: None, lambda b: None, 1000, 10)
        self.assertEqual(caught.exception.code, 'command_limit')
        with self.assertRaises(D.Refused) as caught:
            D.run_child([sys.executable, '-I', '-c', 'import time;time.sleep(30)'], lambda b: None, lambda b: None, 1000, .5)
        self.assertEqual(caught.exception.code, 'command_timeout')


if __name__ == '__main__':
    unittest.main()
