#!/usr/bin/env python3
"""NAVER 광고센터 월간·진행분·상품 자료 전송 현황 — 읽기 전용 진단.

No app HTTP, DB open, env value output, file content read, or mutation.
Docker reads only: one ``ps`` by fixed compose labels, ``inspect`` with a fixed template, and ``logs`` since
the running container started. Log lines are processed one by one in bounded memory and never kept; only
fixed words, counts, months and UTC times leave. Possibility numbers, revisions, notes, exception text and
environment values are never echoed.

The engine (product commit ``SOURCE``) writes the lines this helper reads:
- ``INFO naver_runtime.scheduler 월간 숫자 현황: …`` / ``진행분 현황: …`` — hourly per-status counts only.
- ``INFO naver_engine.monthly_send 월간 숫자 전송: 가망 <n> · <YYYY-MM> · <revision> · <code>``
- ``INFO naver_engine.running_send 진행분 전송: 가망 <n> · <YYYY-MM> · <code>``
- ``INFO naver_runtime.scheduler 상품 자료 현황: …`` — hourly per-status counts only (no month: one rolling window).
- ``INFO naver_engine.ad_product_send 상품 자료 전송: 가망 <n> · <copy|withdraw> · <code>``
- fixed ``ERROR naver_runtime.scheduler …`` failure / stop / rest lines.
"""
import json
import os
import re
import resource
import selectors
import signal
import subprocess
import sys
import tempfile
import time
from collections import Counter
from datetime import datetime, timezone

SCHEMA = 'naver-send-status-v2'
SOURCE = 'fc0b6dc5102028b4c7789da405821aef8f54a078'
IMAGE = 'sha256:3a5cc4dc94d3802c907ae62f85ded3ecca12681fd5c85e1d3400be13b3f8df5d'
PROJECT = 'naver-engine'
SERVICE = 'naver-engine'
SWITCH = 'NAVER_ENGINE_MONTHLY_ENABLED'
PRODUCT_SWITCH = 'NAVER_ENGINE_PRODUCT_SPEND_ENABLED'
SWITCH_WORDS = ('on', 'off', 'invalid', 'absent', 'duplicate')
ENV = {'PATH': '/usr/sbin:/usr/bin:/sbin:/bin', 'LANG': 'C', 'LC_ALL': 'C'}
MAX_LOG = 512 * 1024 * 1024     # bytes streamed from docker logs (never held)
MAX_LINE = 16384                # longer lines are counted as overlong and skipped
MAX_RECENT = 10                 # newest status rows released per kind
MAX_KEPT = 2000                 # status rows kept in memory (hourly lines — far below this)
LOG_SECONDS = 150
HELPER_SECONDS = 180
ERRORS = frozenset(('arguments_refused', 'uid_required', 'platform_refused', 'container_missing',
    'container_unexpected', 'container_changed', 'docker_failed', 'json_refused', 'command_timeout',
    'command_limit', 'child_cleanup_failed', 'interrupted', 'log_shape_refused', 'output_refused',
    'internal_failure'))
MONTHLY_CODES = frozenset(('DONE', 'BUDGET', 'NOT_READY', 'AUTH', 'AUTH_WAIT', 'FAILED', 'OUTSIDE_WINDOW',
    'DISABLED', 'unrecognized'))
RUNNING_CODES = frozenset(('DONE', 'BUDGET', 'NOT_READY', 'AUTH', 'REJECT_REST', 'FAILED', 'OUTSIDE_WINDOW',
    'DISABLED', 'unrecognized'))
# ad_product_send.run_product codes (the status line is skipped for OUTSIDE_WINDOW · DISABLED; FAILED never reaches it).
PRODUCT_CODES = RUNNING_CODES
PRODUCT_KINDS = frozenset(('copy', 'withdraw', 'unrecognized'))   # ad_product_send.KIND_COPY · KIND_WITHDRAW
# result.reason / MonthlySendError.code words of the pinned product (erp_monthly.py · *_send.py).
SEND_CODES = frozenset(('stored', 'duplicate', 'older', 'no-client', 'call-cap', 'network', 'other', 'status',
    'too-large', 'not-json', 'bad-shape', 'body-shape', 'status-4xx', 'status-5xx', 'status-other',
    'unrecognized'))
KINDS = frozenset(('StoreBusy', 'StoreError', 'StoreRefused', 'OperationalError', 'IntegrityError',
    'DatabaseError', 'ProgrammingError', 'DataError', 'InterfaceError', 'InternalError', 'NotSupportedError',
    'TimeoutError', 'OSError', 'PermissionError', 'FileNotFoundError', 'RuntimeError', 'ValueError',
    'TypeError', 'KeyError', 'AttributeError', 'IndexError', 'MemoryError', 'ConnectionRefusedError',
    'ConnectionResetError', 'BrokenPipeError', 'RemoteDisconnected', 'MonthlyTableMismatch', 'RunningTableMismatch',
    'MonthlyCampaignLate', 'ProductTableMismatch', 'ProductLate', 'ProductReceiptLost', 'ProductBudget',
    'MonthlySendError', 'MonthlyRejected', 'MonthlyInvalid', 'MonthlyWriteForbidden', 'CredentialsMissing',
    'unrecognized'))
JOBS = frozenset(('product_source', 'market_source', 'learning_sources', 'org', 'stages', 'accounts', 'pairing',
    'inventory_catalog', 'inventory', 'reports', 'readiness', 'morning', 'alerts', 'backup', 'metrics',
    'execution', 'retention', 'monthly', 'unrecognized'))
SCHED = r'ERROR naver_runtime\.scheduler '
# (category, pattern, kind group or None). Exact product templates only; free text is never echoed.
EVENTS = (
    ('monthly_failed', SCHED + r'월간 숫자 전송 실패: (\S{1,64})', 1),
    ('monthly_auth_stop', SCHED + r'월간 숫자 전송 중단: 전산이 키를 거절했습니다', None),
    ('running_failed', SCHED + r'진행분 전송 실패: (\S{1,64})', 1),
    ('running_auth_stop', SCHED + r'진행분 전송 중단: 전산이 키를 거절했습니다', None),
    ('running_reject_rest', SCHED + r'진행분 전송 쉼: 전산이 진행분을 잇달아 거절했습니다', None),
    ('running_status_failed', SCHED + r'진행분 현황을 읽지 못했습니다: (\S{1,64})', 1),
    ('monthly_status_failed', SCHED + r'월간 숫자 현황을 읽지 못했습니다: (\S{1,64})', 1),
    ('job_failed', SCHED + r'예약 작업 실패: ([a-z_]{1,32}) (\S{1,64})', 2),
    ('job_record_failed', SCHED + r'예약 작업 실패 기록을 저장하지 못했습니다', None),
    ('cycle_failed', r'ERROR naver_runtime 예약 회차 실패: (\S{1,64})', 1),
    ('product_failed', SCHED + r'상품 자료 전송 실패: (\S{1,64})', 1),
    ('product_auth_stop', SCHED + r'상품 자료 전송 중단: 전산이 키를 거절했습니다', None),
    ('product_reject_rest', SCHED + r'상품 자료 전송 쉼: 전산이 상품 자료를 잇달아 거절했습니다', None),
    ('product_status_failed', SCHED + r'상품 자료 현황을 읽지 못했습니다: (\S{1,64})', 1),
    ('product_record_failed', r'ERROR naver_engine\.ad_product_send 상품 자료 전송 상태를 적지 못했습니다: (\S{1,64})', 1),
)
CATEGORIES = frozenset(c for c, _, _ in EVENTS)
N = r'([0-9]{1,9})'
# Engine possibility numbers: int, 0 < n <= monthly_send.MAX_POSSIBILITY_ID (15 digits), logged with %s — never echoed.
POSSIBILITY = r'[1-9][0-9]{0,14}'
MONTH = r'([0-9]{4}-(?:0[1-9]|1[0-2]))'
YN = r'(예|아니오)'
FLAGS = r' · 표 불일치 ' + YN + r' · 키 거절 ' + YN + r' · 단계 오류 ' + YN + r' · 직전 회차 ([A-Z_]{1,24})'
MONTHLY_STATUS = re.compile(r'INFO naver_runtime\.scheduler 월간 숫자 현황: ' + MONTH
    + r' · 반영 ' + N + r' · 대기 ' + N + r' · 광고주 없음 ' + N + r' · 거절 ' + N + r' · 밀려남 ' + N
    + r' · 포기 ' + N + r' · 범위 오류 ' + N + r' · 낼 것 없음 ' + N + r' · 처음 본 시각 ' + N
    + r' · 가장 오래된 대기 (없음|[0-9]{1,6}시간)' + FLAGS)
MONTHLY_BLANK = re.compile(r'INFO naver_runtime\.scheduler 월간 숫자 현황: 집계 없음\(송신 멈춤\)' + FLAGS)
RUNNING_STATUS = re.compile(r'INFO naver_runtime\.scheduler 진행분 현황: ' + MONTH
    + r' · 반영 ' + N + r' · 대기 ' + N + r' · 광고주 없음 ' + N + r' · 거절 ' + N + r' · 보낼 것 없음 ' + N
    + r' · 직전 회차 ([A-Z_]{1,24})')
MONTHLY_SEND = re.compile(r'INFO naver_engine\.monthly_send 월간 숫자 전송: 가망 ' + POSSIBILITY + r' · ' + MONTH
    + r' · \S{1,128} · (\S{1,32})')
RUNNING_SEND = re.compile(r'INFO naver_engine\.running_send 진행분 전송: 가망 ' + POSSIBILITY + r' · ' + MONTH
    + r' · (\S{1,32})')
PRODUCT_STATUS = re.compile(r'INFO naver_runtime\.scheduler 상품 자료 현황: 반영 ' + N + r' · 대기 ' + N
    + r' · 광고주 없음 ' + N + r' · 거절 ' + N + r' · 보낼 것 없음 ' + N + r' · 철회 완료 ' + N
    + r' · 직전 회차 ([A-Z_]{1,24})')
PRODUCT_SEND = re.compile(r'INFO naver_engine\.ad_product_send 상품 자료 전송: 가망 ' + POSSIBILITY
    + r' · (\S{1,16}) · (\S{1,32})')
MONTHLY_COPY = re.compile(r'INFO naver_engine\.monthly_send 월간 숫자 사본: 가망 ' + POSSIBILITY + r' · .{1,400}')
MONTHLY_TOP = re.compile(r'INFO naver_engine\.monthly_send 월간 상위 캠페인 비움: 가망 ' + POSSIBILITY + r' · .{1,400}')
LOGGER = re.compile(r'(DEBUG|INFO|WARNING|ERROR|CRITICAL) (\S{1,80})(?: |\Z)')
# Exact logging.getLogger names of the pinned product. Any other name is folded into 'other' — never echoed.
LOGGER_NAMES = frozenset(('naver_engine', 'naver_runtime', 'naver_runtime.scheduler', 'naver_engine.web',
    'naver_engine.running_send', 'naver_engine.read', 'naver_engine.monthly_send', 'naver_engine.monthly_campaigns',
    'naver_engine.erp_read', 'naver_engine.erp_alert', 'naver_engine.morning', 'naver_engine.ad_product_send'))
LOGGER_KEYS = frozenset('%s %s' % (level, name) for level in ('DEBUG', 'INFO', 'WARNING', 'ERROR', 'CRITICAL')
    for name in LOGGER_NAMES) | {'other'}
STAMP = re.compile(r'([0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2})(?:\.([0-9]{1,9}))?(Z|[+-][0-9]{2}:[0-9]{2})\Z')
CONTAINER_ID = re.compile(r'[0-9a-f]{64}\Z')
MONTHLY_KEYS = ('applied', 'pending', 'no_client', 'rejected', 'superseded', 'abandoned', 'invalid', 'waiting',
    'first_seen')
RUNNING_KEYS = ('applied', 'pending', 'no_client', 'rejected', 'idle')
PRODUCT_KEYS = ('applied', 'pending', 'no_client', 'rejected', 'idle', 'withdrawn')


class Refused(Exception):
    def __init__(self, code):
        self.code = code if code in ERRORS else 'internal_failure'
        super().__init__(self.code)


def require(ok, code):
    if not ok:
        raise Refused(code)


def integer(value, limit=2**63-1):
    return type(value) is int and 0 <= value <= limit


def decode(raw):
    def unique(pairs):
        out = {}
        for key, value in pairs:
            require(key not in out, 'json_refused')
            out[key] = value
        return out
    try:
        return json.loads(raw, object_pairs_hook=unique,
            parse_constant=lambda _: (_ for _ in ()).throw(Refused('json_refused')))
    except (ValueError, UnicodeError, RecursionError):
        raise Refused('json_refused') from None


def timestamp(value):
    match = STAMP.fullmatch(value) if isinstance(value, str) else None
    require(match is not None, 'log_shape_refused')
    try:
        text = match[1] + ('.' + (match[2] + '000000')[:6] if match[2] else '')
        return datetime.fromisoformat(text + ('+00:00' if match[3] == 'Z' else match[3])).astimezone(timezone.utc).isoformat()
    except ValueError:
        raise Refused('log_shape_refused') from None


def _switch_values(entries, switch=SWITCH):
    """Each entry is that one variable's whole ``NAME=value`` (Docker split it only to compare the name)."""
    values = []
    for entry in entries:
        require(isinstance(entry, str), 'container_unexpected')
        name, sep, value = entry.partition('=')
        require(name == switch and sep == '=', 'container_unexpected')
        values.append(value)
    return values


def switch_word(values):
    """Product config._flag rule. Only the word leaves — never the raw value."""
    require(isinstance(values, list) and all(isinstance(v, str) for v in values), 'container_unexpected')
    if not values:
        return 'absent'
    if len(values) > 1:
        return 'duplicate'
    value = values[0].strip().lower()
    if value in ('false', 'off', '0', ''):
        return 'off'
    if value in ('true', 'on', '1'):
        return 'on'
    return 'invalid'


def send_code(word):
    if word in SEND_CODES:
        return word
    match = re.fullmatch(r'status-([0-9]{3})', word)
    if match is None:
        return 'unrecognized'
    return 'status-4xx' if match[1][0] == '4' else 'status-5xx' if match[1][0] == '5' else 'status-other'


def run_child(argv, on_out, on_err, limit, timeout):
    """Run one fixed argv; feed stdout/stderr chunks to callbacks. Bounded bytes/time; child always reaped."""
    child = None; previous = {}; state = {'spawning': False, 'pending': False}; total = 0
    def stop(*_):
        state['pending'] = True
        for number in previous: signal.signal(number, signal.SIG_IGN)
        if not state['spawning']: raise Refused('interrupted')
    try:
        numbers = (signal.SIGINT, signal.SIGHUP, signal.SIGTERM)
        mask = signal.pthread_sigmask(signal.SIG_BLOCK, numbers)
        try:
            for number in numbers:
                previous[number] = signal.getsignal(number)
                if previous[number] != signal.SIG_IGN: signal.signal(number, stop)
        finally: signal.pthread_sigmask(signal.SIG_SETMASK, mask)
        state['spawning'] = True
        try: child = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            env=ENV, shell=False, start_new_session=True)
        finally: state['spawning'] = False
        require(not state['pending'], 'interrupted'); end = time.monotonic() + timeout
        with selectors.DefaultSelector() as selected:
            selected.register(child.stdout, selectors.EVENT_READ, on_out)
            selected.register(child.stderr, selectors.EVENT_READ, on_err)
            while selected.get_map():
                require(time.monotonic() < end, 'command_timeout')
                for key, _ in selected.select(min(.2, max(.001, end - time.monotonic()))):
                    block = os.read(key.fd, 65536)
                    if not block: selected.unregister(key.fileobj); continue
                    total += len(block)
                    require(total <= limit, 'command_limit')
                    key.data(block)
        return child.wait(timeout=max(.01, end - time.monotonic()))
    finally:
        mask = signal.pthread_sigmask(signal.SIG_BLOCK, tuple(previous))
        try:
            for number in previous: signal.signal(number, signal.SIG_IGN)
        finally: signal.pthread_sigmask(signal.SIG_SETMASK, mask)
        safe = True
        try:
            if child is not None:
                try:
                    if child.poll() is None:
                        try: os.killpg(child.pid, signal.SIGKILL)
                        except ProcessLookupError: pass
                except OSError: safe = False
                try: child.wait(timeout=5)
                except Exception: safe = False
                for stream in (child.stdout, child.stderr):
                    try: stream.close()
                    except Exception: safe = False
            require(safe, 'child_cleanup_failed')
        finally:
            mask = signal.pthread_sigmask(signal.SIG_BLOCK, tuple(previous))
            try:
                for number, handler in previous.items(): signal.signal(number, handler)
            finally: signal.pthread_sigmask(signal.SIG_SETMASK, mask)


def command(argv, limit=16384, timeout=8):
    out, err = bytearray(), bytearray()
    code = run_child(argv, out.extend, err.extend, limit, timeout)
    return bytes(out), code


class Lines:
    """Split a byte stream into lines without keeping more than one partial line."""
    def __init__(self, sink):
        self.sink, self.partial, self.overlong = sink, bytearray(), False

    def feed(self, block):
        start = 0
        while True:
            end = block.find(b'\n', start)
            if end < 0:
                if not self.overlong:
                    self.partial.extend(block[start:])
                    if len(self.partial) > MAX_LINE:
                        self.partial.clear(); self.overlong = True
                return
            if self.overlong:
                self.sink(None)
            else:
                self.partial.extend(block[start:end])
                self.sink(bytes(self.partial) if len(self.partial) <= MAX_LINE else None)
            self.partial.clear(); self.overlong = False
            start = end + 1

    def close(self):
        if self.overlong:
            self.sink(None)
        elif self.partial:
            self.sink(bytes(self.partial))
        self.partial.clear(); self.overlong = False


class Docker:
    def __init__(self, config, runner=command, streamer=run_child):
        self.config, self.runner, self.streamer = config, runner, streamer

    def argv(self, *args):
        return ['/usr/bin/docker', '--host', 'unix:///var/run/docker.sock', '--config', self.config, *args]

    def run(self, *args):
        out, code = self.runner(self.argv(*args), limit=16384, timeout=8)
        require(code == 0, 'docker_failed')
        return out

    def find(self):
        out = self.run('ps', '--no-trunc', '--filter', 'label=com.docker.compose.project=' + PROJECT,
            '--filter', 'label=com.docker.compose.service=' + SERVICE, '--filter', 'status=running',
            '--format', '{{.ID}}')
        try:
            ids = out.decode('ascii').split()
        except UnicodeError:
            raise Refused('container_unexpected') from None
        require(ids, 'container_missing')
        require(len(ids) == 1 and CONTAINER_ID.fullmatch(ids[0]), 'container_unexpected')
        return ids[0]

    def state(self, identifier):
        # Only the two switch values are extracted from the environment; every other variable stays inside Docker.
        def pick(field, name):
            return ('"' + field + '":[{{range $i, $e := .Config.Env}}{{$p := split $e "="}}'
                '{{if eq (index $p 0) "' + name + '"}}{{json $e}},{{end}}{{end}}null]')
        template = ('{"id":{{json .Id}},"image":{{json .Image}},"running":{{json .State.Running}},'
            '"paused":{{json .State.Paused}},"restarting":{{json .State.Restarting}},'
            '"started_at":{{json .State.StartedAt}},"restart_count":{{json .RestartCount}},'
            '"source":{{json (index .Config.Labels "metainc.naver.preview.source")}},'
            + pick('switch', SWITCH) + ',' + pick('product_switch', PRODUCT_SWITCH) + '}')
        value = decode(self.run('inspect', '--type', 'container', '--format', template, identifier))
        require(isinstance(value, dict) and set(value) == set(
            'id image running paused restarting started_at restart_count source switch product_switch'.split()),
            'container_unexpected')
        require(value['id'] == identifier and integer(value['restart_count'])
            and all(type(value[k]) is bool for k in ('running', 'paused', 'restarting'))
            and value['running'] and not value['paused'] and not value['restarting']
            and isinstance(value['source'], str)
            and all(isinstance(value[k], list) and value[k] and value[k][-1] is None for k in ('switch', 'product_switch')),
            'container_unexpected')
        require(value['image'] == IMAGE, 'container_unexpected')
        timestamp(value['started_at'])
        return dict(id=value['id'], image=value['image'], started_at=value['started_at'],
            restart_count=value['restart_count'], source_matches=value['source'] == SOURCE,
            monthly_switch=switch_word(_switch_values(value['switch'][:-1])),
            product_switch=switch_word(_switch_values(value['product_switch'][:-1], PRODUCT_SWITCH)))

    def logs(self, identifier, started_at, sink):
        out, err = Lines(sink), Lines(sink)
        code = self.streamer(self.argv('logs', '--since', started_at, '--timestamps', identifier),
            out.feed, err.feed, MAX_LOG, LOG_SECONDS)
        out.close(); err.close()
        require(code == 0, 'docker_failed')


def _event(table, key, at):
    row = table.setdefault(key, dict(count=0, first_at=at, last_at=at, kinds=Counter()))
    row['count'] += 1
    row['first_at'], row['last_at'] = min(row['first_at'], at), max(row['last_at'], at)
    return row


class Projection:
    """Fold log lines into fixed counters. A line is never stored."""
    def __init__(self):
        self.entries = self.ignored = self.overlong = self.undated = 0
        self.first_at = self.last_at = None
        self.loggers = Counter()
        self.monthly, self.running, self.product = [], [], []
        self.monthly_total = self.running_total = self.product_total = 0
        self.monthly_by_last, self.running_by_last, self.product_by_last = Counter(), Counter(), Counter()
        self.product_sends, self.product_send_kinds = Counter(), Counter()
        self.monthly_blank = None
        self.monthly_sends, self.running_sends = Counter(), Counter()
        self.monthly_send_months, self.running_send_months = Counter(), Counter()
        self.copies = self.tops = 0
        self.events, self.jobs = {}, {}

    def __call__(self, line):
        self.entries += 1
        if line is None:
            self.overlong += 1
            return
        try:
            tick, _, message = line.decode('utf-8').rstrip('\r').partition(' ')
            at = timestamp(tick)
        except (Refused, UnicodeError):
            self.ignored += 1; self.undated += 1
            return
        self.first_at = at if self.first_at is None else min(self.first_at, at)
        self.last_at = at if self.last_at is None else max(self.last_at, at)
        head = LOGGER.match(message)
        key = '%s %s' % (head[1], head[2]) if head else 'other'
        self.loggers[key if key in LOGGER_KEYS else 'other'] += 1
        if not self.match(message, at):
            self.ignored += 1

    def match(self, message, at):
        found = MONTHLY_STATUS.fullmatch(message)
        if found:
            last = found[15] if found[15] in MONTHLY_CODES else 'unrecognized'
            wait = None if found[11] == '없음' else int(found[11][:-2])
            row = dict(at=at, month=found[1], **{k: int(found[i + 2]) for i, k in enumerate(MONTHLY_KEYS)},
                oldest_wait_hours=wait, mismatch=found[12] == '예', auth=found[13] == '예',
                step_error=found[14] == '예', last=last)
            self.monthly_total += 1; self.monthly_by_last[last] += 1
            self.keep(self.monthly, row)
            return True
        found = MONTHLY_BLANK.fullmatch(message)
        if found:
            last = found[4] if found[4] in MONTHLY_CODES else 'unrecognized'
            self.monthly_total += 1; self.monthly_by_last[last] += 1
            blank = self.monthly_blank or dict(count=0, first_at=at, last_at=at)
            blank['count'] += 1
            blank['first_at'], blank['last_at'] = min(blank['first_at'], at), max(blank['last_at'], at)
            self.monthly_blank = blank
            return True
        found = RUNNING_STATUS.fullmatch(message)
        if found:
            last = found[7] if found[7] in RUNNING_CODES else 'unrecognized'
            row = dict(at=at, month=found[1], **{k: int(found[i + 2]) for i, k in enumerate(RUNNING_KEYS)}, last=last)
            self.running_total += 1; self.running_by_last[last] += 1
            self.keep(self.running, row)
            return True
        found = PRODUCT_STATUS.fullmatch(message)
        if found:
            last = found[7] if found[7] in PRODUCT_CODES else 'unrecognized'
            row = dict(at=at, **{k: int(found[i + 1]) for i, k in enumerate(PRODUCT_KEYS)}, last=last)
            self.product_total += 1; self.product_by_last[last] += 1
            self.keep(self.product, row)
            return True
        found = PRODUCT_SEND.fullmatch(message)
        if found:
            self.product_send_kinds[found[1] if found[1] in PRODUCT_KINDS else 'unrecognized'] += 1
            self.product_sends[send_code(found[2])] += 1
            return True
        found = MONTHLY_SEND.fullmatch(message)
        if found:
            self.monthly_sends[send_code(found[2])] += 1; self.monthly_send_months[found[1]] += 1
            return True
        found = RUNNING_SEND.fullmatch(message)
        if found:
            self.running_sends[send_code(found[2])] += 1; self.running_send_months[found[1]] += 1
            return True
        if MONTHLY_COPY.fullmatch(message):
            self.copies += 1
            return True
        if MONTHLY_TOP.fullmatch(message):
            self.tops += 1
            return True
        for category, pattern, group in EVENTS:
            found = re.fullmatch(pattern, message)
            if found is None:
                continue
            row = _event(self.events, category, at)
            kind = None if group is None else found[group] if found[group] in KINDS else 'unrecognized'
            if kind is not None:
                row['kinds'][kind] += 1
            if category == 'job_failed':
                item = _event(self.jobs, found[1] if found[1] in JOBS else 'unrecognized', at)
                item['kinds'][kind] += 1
            return True
        return False

    @staticmethod
    def keep(rows, row):
        rows.append(row)
        if len(rows) > MAX_KEPT:
            rows.sort(key=lambda r: r['at']); del rows[:-MAX_RECENT]

    def report(self):
        def recent(rows):
            return sorted(rows, key=lambda r: r['at'])[-MAX_RECENT:]
        def plain(table):
            return {k: dict(count=v['count'], first_at=v['first_at'], last_at=v['last_at'], kinds=dict(v['kinds']))
                    for k, v in table.items()}
        return dict(scope='since_container_start', entries_inspected=self.entries, ignored_entries=self.ignored,
            overlong_entries=self.overlong, undated_entries=self.undated, first_at=self.first_at, last_at=self.last_at,
            loggers=dict(self.loggers),
            monthly_status=dict(count=self.monthly_total, by_last=dict(self.monthly_by_last),
                blank=self.monthly_blank, recent=recent(self.monthly)),
            running_status=dict(count=self.running_total, by_last=dict(self.running_by_last),
                recent=recent(self.running)),
            product_status=dict(count=self.product_total, by_last=dict(self.product_by_last),
                recent=recent(self.product)),
            product_sends=dict(codes=dict(self.product_sends), kinds=dict(self.product_send_kinds)),
            monthly_sends=dict(codes=dict(self.monthly_sends), months=dict(self.monthly_send_months)),
            running_sends=dict(codes=dict(self.running_sends), months=dict(self.running_send_months)),
            monthly_copies=self.copies, monthly_top_cleared=self.tops,
            events=plain(self.events), jobs=plain(self.jobs))


def empty_report():
    return dict(schema=SCHEMA, status='failed', error=None, read_only=True, database_opened=False,
        application_http_calls=0, mutations=0, env_values_echoed=False, container=None, logs=None,
        postflight_unchanged=False, child_cleanup_confirmed=True)


def diagnose(docker):
    result = empty_report()
    try:
        identifier = docker.find()
        before = docker.state(identifier)
        projection = Projection()
        docker.logs(identifier, before['started_at'], projection)
        after = docker.state(identifier)
        require(after == before and docker.find() == identifier, 'container_changed')
        result.update(status='observed', postflight_unchanged=True, logs=projection.report(),
            container=dict(running=True, started_at=timestamp(before['started_at']),
                restart_count=before['restart_count'], image_matches=True,
                source_matches=before['source_matches'], monthly_switch=before['monthly_switch'],
                product_switch=before['product_switch']))
    except BaseException as error:
        result = empty_report()
        result['error'] = error.code if isinstance(error, Refused) else 'internal_failure'
        if result['error'] == 'child_cleanup_failed':
            result['child_cleanup_confirmed'] = False
    return result


def _time(value):
    require(isinstance(value, str) and timestamp(value) == value, 'output_refused')


def _counted(table, words, limit):
    require(isinstance(table, dict) and set(table) <= words
        and all(integer(n, limit) and n > 0 for n in table.values()), 'output_refused')


def _months(table, limit):
    require(isinstance(table, dict) and len(table) <= 24 and all(
        isinstance(k, str) and re.fullmatch(MONTH, k) and integer(n, limit) and n > 0
        for k, n in table.items()), 'output_refused')


def validate_report(value):
    try:
        return _validate(value)
    except Refused:
        raise
    except Exception:
        raise Refused('output_refused') from None


def _validate(value):
    require(isinstance(value, dict) and set(value) == set(empty_report()), 'output_refused')
    require(value['schema'] == SCHEMA and value['read_only'] is True and value['database_opened'] is False
        and value['application_http_calls'] == 0 and type(value['application_http_calls']) is int
        and value['mutations'] == 0 and type(value['mutations']) is int and value['env_values_echoed'] is False
        and type(value['postflight_unchanged']) is bool and type(value['child_cleanup_confirmed']) is bool
        and value['status'] in ('observed', 'failed'), 'output_refused')
    if value['status'] == 'failed':
        require(value['error'] in ERRORS and value['postflight_unchanged'] is False
            and value['container'] is None and value['logs'] is None, 'output_refused')
        return value
    require(value['error'] is None and value['postflight_unchanged'] is True
        and value['child_cleanup_confirmed'] is True, 'output_refused')
    box = value['container']
    require(isinstance(box, dict) and set(box) == set(
        'running started_at restart_count image_matches source_matches monthly_switch product_switch'.split())
        and box['running'] is True and box['image_matches'] is True and type(box['source_matches']) is bool
        and integer(box['restart_count']) and box['monthly_switch'] in SWITCH_WORDS
        and box['product_switch'] in SWITCH_WORDS, 'output_refused')
    _time(box['started_at'])
    logs = value['logs']
    require(isinstance(logs, dict) and set(logs) == set(
        ('scope entries_inspected ignored_entries overlong_entries undated_entries first_at last_at loggers monthly_status '
         'running_status product_status monthly_sends running_sends product_sends monthly_copies monthly_top_cleared '
         'events jobs').split())
        and logs['scope'] == 'since_container_start', 'output_refused')
    total = logs['entries_inspected']
    require(integer(total) and integer(logs['ignored_entries'], total) and integer(logs['overlong_entries'], total)
        and integer(logs['undated_entries'], logs['ignored_entries'])
        and integer(logs['monthly_copies'], total) and integer(logs['monthly_top_cleared'], total), 'output_refused')
    require((logs['first_at'] is None) == (logs['last_at'] is None), 'output_refused')
    if logs['first_at'] is not None:
        _time(logs['first_at']); _time(logs['last_at'])
        require(logs['first_at'] <= logs['last_at'], 'output_refused')
    loggers = logs['loggers']
    _counted(loggers, LOGGER_KEYS, total)
    require(sum(loggers.values()) == total - logs['overlong_entries'] - logs['undated_entries'], 'output_refused')
    for name, keys, codes in (('monthly_status', MONTHLY_KEYS, MONTHLY_CODES),
                              ('running_status', RUNNING_KEYS, RUNNING_CODES),
                              ('product_status', PRODUCT_KEYS, PRODUCT_CODES)):
        box = logs[name]
        fields = {'count', 'by_last', 'recent'} | ({'blank'} if name == 'monthly_status' else set())
        require(isinstance(box, dict) and set(box) == fields and integer(box['count'], total), 'output_refused')
        _counted(box['by_last'], codes, total)
        require(sum(box['by_last'].values()) == box['count'], 'output_refused')
        rows = box['recent']
        require(isinstance(rows, list) and len(rows) <= min(MAX_RECENT, box['count']), 'output_refused')
        extra = {'oldest_wait_hours', 'mismatch', 'auth', 'step_error'} if name == 'monthly_status' else set()
        month = set() if name == 'product_status' else {'month'}   # the product window is rolling — no month
        for row in rows:
            require(isinstance(row, dict) and set(row) == {'at', 'last', *month, *keys, *extra}
                and (not month or isinstance(row['month'], str) and re.fullmatch(MONTH, row['month']))
                and row['last'] in codes and all(integer(row[k], 10**9) for k in keys), 'output_refused')
            _time(row['at'])
            if extra:
                require((row['oldest_wait_hours'] is None or integer(row['oldest_wait_hours'], 10**6))
                    and all(type(row[k]) is bool for k in ('mismatch', 'auth', 'step_error')), 'output_refused')
        require([r['at'] for r in rows] == sorted(r['at'] for r in rows), 'output_refused')
        if name == 'monthly_status':
            blank = box['blank']
            if blank is not None:
                require(isinstance(blank, dict) and set(blank) == {'count', 'first_at', 'last_at'}
                    and integer(blank['count'], box['count']) and blank['count'] > 0, 'output_refused')
                _time(blank['first_at']); _time(blank['last_at'])
    for name in ('monthly_sends', 'running_sends'):
        box = logs[name]
        require(isinstance(box, dict) and set(box) == {'codes', 'months'}, 'output_refused')
        _counted(box['codes'], SEND_CODES, total); _months(box['months'], total)
        require(sum(box['codes'].values()) == sum(box['months'].values()), 'output_refused')
    box = logs['product_sends']
    require(isinstance(box, dict) and set(box) == {'codes', 'kinds'}, 'output_refused')
    _counted(box['codes'], SEND_CODES, total); _counted(box['kinds'], PRODUCT_KINDS, total)
    require(sum(box['codes'].values()) == sum(box['kinds'].values()), 'output_refused')
    for name, words in (('events', CATEGORIES), ('jobs', JOBS)):
        table = logs[name]
        require(isinstance(table, dict) and set(table) <= words, 'output_refused')
        for item in table.values():
            require(isinstance(item, dict) and set(item) == {'count', 'first_at', 'last_at', 'kinds'}
                and integer(item['count'], total) and item['count'] > 0, 'output_refused')
            _counted(item['kinds'], KINDS, item['count'])
            _time(item['first_at']); _time(item['last_at'])
            require(item['first_at'] <= item['last_at'], 'output_refused')
    failed = logs['events'].get('job_failed')
    require(bool(logs['jobs']) == (failed is not None), 'output_refused')
    if failed is not None:
        require(sum(i['count'] for i in logs['jobs'].values()) == failed['count'], 'output_refused')
    return value


def main(argv=None):
    args = sys.argv[1:] if argv is None else argv
    result = empty_report()
    old_alarm = None
    try:
        require(not args, 'arguments_refused')
        require(os.geteuid() == 0, 'uid_required')
        require(sys.platform == 'linux', 'platform_refused')
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        os.umask(0o077)
        def expired(*_):
            raise Refused('command_timeout')
        old_alarm = signal.signal(signal.SIGALRM, expired)
        signal.alarm(HELPER_SECONDS)
        # A fresh empty Docker CLI config prevents implicit contexts/plugins/credentials.
        with tempfile.TemporaryDirectory(prefix='naver-send-status-config-', dir='/tmp') as config:
            result = diagnose(Docker(config))
        validate_report(result)
    except BaseException as error:
        previous = result.get('child_cleanup_confirmed', True)
        result = empty_report()
        result['error'] = error.code if isinstance(error, Refused) else 'internal_failure'
        result['child_cleanup_confirmed'] = previous and result['error'] != 'child_cleanup_failed'
    finally:
        if old_alarm is not None:
            signal.alarm(0)
            signal.signal(signal.SIGALRM, old_alarm)
    body = json.dumps(result, sort_keys=True, separators=(',', ':'), ensure_ascii=True)
    if len(body.encode()) > 32768:
        result = empty_report(); result['error'] = 'output_refused'
        body = json.dumps(result, sort_keys=True, separators=(',', ':'), ensure_ascii=True)
    print(body)
    return 0 if result['status'] == 'observed' else 2


if __name__ == '__main__':
    sys.exit(main())
