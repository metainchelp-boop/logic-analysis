"""naver-deploy.sh 로컬 시험 — 서버·docker·systemd 없이 가짜 루트와 가짜 명령으로 돌린다.

실행: python3 -m unittest discover -s deploy/naver/tests -v
"""
import contextlib
import fcntl
import hashlib
import io
import itertools
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(os.path.dirname(HERE), 'naver-deploy.sh')
WORKFLOW = os.path.join(os.path.dirname(os.path.dirname(HERE)), '..', '.github', 'workflows', 'naver-deploy.yml')
RELEASES = '/srv/metainc/ad-deploy-staging/releases'
COMPANION = '/srv/metainc/ad-deploy-staging/saved-exports/' + 'a' * 32 + '/naver-saved-exports.override.yml'
C0 = 'c44a66300000000000000000000000000000c0c0'
C1 = 'abceeb7375480000000000000000000000000c1c'
C2 = '2222222222222222222222222222222222222222'
C3 = '3333333333333333333333333333333333333333'
C4 = '4444444444444444444444444444444444444444'
OLD1 = '0101010101010101010101010101010101010101'
OLD2 = '0202020202020202020202020202020202020202'
OLD3 = '0303030303030303030303030303030303030303'
OLD4 = '0404040404040404040404040404040404040404'
FALLBACK = '89a924f2416f0450f38854b531bdf8778558dca6'
# 공개 출력·로그로 새면 안 되는 합성 비밀값(모든 시험의 가짜 서버에 심는다).
CANARY_RUNTIME = 'canary-runtime-secret-7f3a'
CANARY_UNIT = 'canary-unit-secret-91c2'
CANARY_TUNNEL = 'canary-tunnel-secret-3b77'
CANARY_OVERRIDE = 'canary-override-secret-5d10'
CANARY_LABEL = 'canary-label-secret-c0de'
CANARY_TMPFILES = 'canary-tmpfiles-secret-aa01'
CANARIES = (CANARY_RUNTIME, CANARY_UNIT, CANARY_TUNNEL, CANARY_OVERRIDE, CANARY_LABEL, CANARY_TMPFILES)
PRODUCTION_PATHS = ('/var/lib/metainc', '/run/metainc', '/var/backups', '/etc/metainc', 'naver-erp-tunnel',
                    'saved-exports')
MUTATING_DOCKER = ('build', 'tag', 'rmi', 'create', 'rm', 'run', 'stop', 'start', 'kill', 'cp')
MUTATING_SYSTEMCTL = ('start', 'stop', 'restart', 'daemon-reload', 'enable', 'disable', 'reload')


def unit_files(release, companion):
    """옛 실행기 naver_preview_lifecycle.unit_files 와 같은 모양(ExportProxy 로 engine 에 companion 추가)."""
    files = {}
    for number, name in enumerate(('engine', 'relay')):
        dependency = 'metainc-naver-erp-tunnel.service' if name == 'engine' else 'metainc-naver-engine.service'
        compose = ['/usr/bin/docker', 'compose', '--project-name', 'naver-' + name, '-f', release + '/compose.naver-' + name + '.yml']
        if name == 'engine':
            compose += ['-f', release + '/deploy/naver-engine-backup.override.yml']
        compose += ['-f', release + '/preview-' + name + '.override.yml']
        if name == 'engine' and companion:
            compose += ['-f', companion]
        start = ' '.join(compose + ['up', '--no-build', '--no-recreate', '--abort-on-container-exit',
                                    '--exit-code-from', 'naver-' + name, 'naver-' + name])
        stop = ' '.join(compose + ['stop', '--timeout', '45', 'naver-' + name])
        files['metainc-naver-' + name + '.service'] = (
            '[Unit]\nDescription=Naver isolated ' + name + ' supervisor\n'
            'Requires=docker.service ' + dependency + '\nAfter=docker.service ' + dependency +
            '\nAfter=systemd-tmpfiles-setup.service\nStartLimitIntervalSec=0\n\n'
            '[Service]\nType=exec\nUser=root\nGroup=root\nUMask=0077\n'
            'Environment=PATH=/usr/sbin:/usr/bin:/sbin:/bin\n'
            'ExecStartPre=/usr/bin/systemd-tmpfiles --create /etc/tmpfiles.d/metainc-naver-preview.conf\n'
            'Environment=NAVER_FAKE_UNIT_TOKEN=' + CANARY_UNIT + '\n'
            'ExecStart=' + start + '\nExecStop=' + stop + '\nRestart=always\nRestartSec=10s\n'
            'TimeoutStopSec=70s\nStandardOutput=null\nStandardError=null\n\n'
            '[Install]\nWantedBy=multi-user.target\n')
    return files


RUNTIME_ENV_BODY = ('NAVER_ENGINE_EXECUTION_ENABLED=false\nNAVER_ENGINE_INVENTORY_ENABLED=false\n'
                    'NAVER_AUTO_TOKEN_SECRET=' + CANARY_RUNTIME + '\n')
TUNNEL_UNIT_BODY = '[Service]\nEnvironment=TUNNEL_TOKEN=' + CANARY_TUNNEL + '\nExecStart=/usr/bin/ssh tunnel\n'


def source_files(commit, schema, extra=None):
    files = {
        '.dockerignore': '.git\n', 'Dockerfile.naver-engine': 'FROM python:3.12-slim\n',
        'Dockerfile.naver-engine.dockerignore': '**\n', 'Dockerfile.naver-relay': 'FROM python:3.12-slim\n',
        'Dockerfile.naver-relay.dockerignore': '**\n', 'compose.naver-engine.yml': 'name: naver-engine\n',
        'compose.naver-relay.yml': 'name: naver-relay\n', 'backend/requirements.txt': 'fastapi\n',
        'backend/app/__init__.py': '', 'backend/app/naver_entry.py': '# entry\n',
        'deploy/naver-engine-backup.override.yml': 'services: {}\n',
        'naver_engine/__init__.py': '', 'naver_engine/store.py': 'SCHEMA_VERSION = %d   # fake\n' % schema,
        'naver_runtime/__main__.py': '# %s\n' % commit, 'backend/naver_page/index.html': '<p>%s</p>\n' % commit}
    files.update(extra or {})
    return files


def make_tar(path, files):
    with tarfile.open(path, 'w') as archive:
        folders = set()
        for name in sorted(files):
            parts = name.split('/')[:-1]
            for i in range(1, len(parts) + 1):
                folder = '/'.join(parts[:i])
                if folder not in folders:
                    folders.add(folder)
                    info = tarfile.TarInfo(folder + '/')
                    info.type = tarfile.DIRTYPE
                    info.mode = 0o775
                    archive.addfile(info)
            body = files[name].encode()
            info = tarfile.TarInfo(name)
            info.size = len(body)
            info.mode = 0o664
            archive.addfile(info, io.BytesIO(body))


class FakeHost:
    def __init__(self, base):
        self.base = base
        self.root = os.path.join(base, 'root')
        self.bin = os.path.join(base, 'bin')
        os.makedirs(self.bin)
        shutil.copy(os.path.join(HERE, 'fakehost.py'), self.bin)
        tools = ['docker', 'systemctl', 'curl', 'cp', 'sqlite3', 'du', 'journalctl', 'nginx']
        if shutil.which('flock') is None:
            tools.append('flock')
        # 배포 스크립트의 python3 를 시험 인터프리터로 고정한다(macOS 의 /usr/bin/python3 xcrun 대역은 fd 3 을 넘기지 않는다).
        os.symlink(sys.executable, os.path.join(self.bin, 'python3'))
        for tool in tools:
            path = os.path.join(self.bin, tool)
            with open(path, 'w') as handle:
                handle.write('#!%s\nimport sys\nsys.path.insert(0, %r)\nimport fakehost\nfakehost.main(%r)\n'
                             % (sys.executable, self.bin, tool))
            os.chmod(path, 0o755)
        self.config = {'root': self.root, 'extra_labels': {'vendor.secret': CANARY_LABEL}}
        self.write_config()
        self.state = {'images': {}, 'containers': {}, 'units': {}, 'seq': 100, 'clock': 0}
        self.build_host()

    def write_config(self):
        with open(os.path.join(self.bin, 'config.json'), 'w') as handle:
            json.dump(self.config, handle)

    def set(self, **values):
        self.config.update(values)
        self.write_config()

    def file(self, path, body, mode=0o644):
        full = self.root + path
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, 'w') as handle:
            handle.write(body)
        os.chmod(full, mode)

    def read(self, path):
        with open(self.root + path) as handle:
            return handle.read()

    def build_host(self):
        release = RELEASES + '/naver-' + C0
        for name, body in source_files(C0, 21).items():
            self.file(release + '/' + name, body)
        self.file(release + '/preview-engine.override.yml',
                  'services:\n  naver-engine:\n    image: metainc/naver-engine:%s\n' % C0, 0o600)
        self.file(release + '/preview-relay.override.yml',
                  'services:\n  naver-relay:\n    image: metainc/naver-relay:%s\n    environment:\n      NAVER_AUTO_WEB: "on"\n'
                  '      NAVER_FAKE_OVERRIDE_TOKEN: "%s"\n' % (C0, CANARY_OVERRIDE), 0o600)
        self.file(COMPANION, '{"services":{"naver-engine":{}}}\n')
        units = unit_files(release, COMPANION)
        for name, body in units.items():
            self.file('/etc/systemd/system/' + name, body)
        self.file('/etc/systemd/system/metainc-naver-erp-tunnel.service', TUNNEL_UNIT_BODY)
        self.file('/etc/tmpfiles.d/metainc-naver-preview.conf',
                  'd /run/metainc 0755 root root -\nf /etc/fake 0600 root root - %s\n' % CANARY_TMPFILES)
        self.file('/etc/metainc/naver-engine/runtime.env', RUNTIME_ENV_BODY, 0o600)
        self.file('/etc/nginx/nginx.conf', 'user www-data;\n')
        self.file('/var/lib/metainc/naver-engine/engine.db', 'SQLite format 3\0' + 'x' * 4000, 0o640)
        self.file('/var/lib/metainc/naver-engine/engine.db-wal', 'wal' * 100, 0o640)
        os.makedirs(self.root + '/var/backups/metainc/naver-engine')
        os.makedirs(self.root + '/run/metainc/naver-engine')
        os.makedirs(self.root + '/run/metainc/naver-relay')
        os.makedirs(self.root + '/var/lib/docker')
        images = {}
        for name in ('engine', 'relay'):
            identity = 'sha256:' + hashlib.sha256(('old-' + name).encode()).hexdigest()
            images[name] = identity
            self.state['images'][identity] = {'tags': ['metainc/naver-%s:%s' % (name, C0)], 'user': '10001:10001',
                                              'labels': {'metainc.naver.preview.source': C0}, 'schema': 21}
        unrelated = 'sha256:' + 'f' * 64
        self.state['images'][unrelated] = {'tags': ['metainc/naver-engine:local-review'], 'user': '10001:10001',
                                           'labels': {}, 'schema': 21}
        for name in ('engine', 'relay'):
            self.state['units']['metainc-naver-%s.service' % name] = {
                'active': 'inactive', 'pid': 0, 'enabled': 'enabled', 'loaded': units['metainc-naver-%s.service' % name]}
        self.state['units']['docker.service'] = {'active': 'active', 'pid': 1}
        self.state['units']['metainc-naver-erp-tunnel.service'] = {'active': 'active', 'pid': 2}
        self.old_images = images
        self.save_state()
        # 지금 운영처럼 두 서비스를 가짜 systemd 로 띄운다(컨테이너 env·mount 가 가짜 compose 설정과 같아진다).
        for name in ('engine', 'relay'):
            subprocess.run([os.path.join(self.bin, 'systemctl'), 'start', 'metainc-naver-%s.service' % name], check=True)
        self.clear_calls()

    def save_state(self):
        with open(os.path.join(self.bin, 'state.json'), 'w') as handle:
            json.dump(self.state, handle)

    def load_state(self):
        with open(os.path.join(self.bin, 'state.json')) as handle:
            return json.load(handle)

    def calls(self):
        path = os.path.join(self.bin, 'calls.log')
        if not os.path.exists(path):
            return []
        with open(path) as handle:
            return [json.loads(line) for line in handle]

    def clear_calls(self):
        path = os.path.join(self.bin, 'calls.log')
        if os.path.exists(path):
            os.unlink(path)

    def tar(self, commit, schema=21, extra=None):
        path = os.path.join(self.base, 'source-%s.tar' % commit[:8])
        make_tar(path, source_files(commit, schema, extra))
        return path

    def run(self, *args, **env):
        environment = {'PATH': self.bin + ':' + os.path.dirname(sys.executable) + ':/usr/bin:/bin:/usr/sbin:/sbin',
                       'HOME': self.base, 'TMPDIR': self.base,
                       'NAVER_DEPLOY_ROOT': self.root, 'NAVER_DEPLOY_HOLD_SECONDS': '1',
                       'NAVER_DEPLOY_READY_TIMEOUT': '2', 'NAVER_DEPLOY_STOP_TIMEOUT': '2',
                       'NAVER_DEPLOY_POLL': '0.05', 'NAVER_DEPLOY_HOLD_POLL': '0.2'}
        environment.update(env)
        return subprocess.run(['bash', SCRIPT] + list(args), env=environment, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, timeout=300)

    def deploy(self, commit, schema=21, extra=None):
        return self.run('deploy', commit, self.tar(commit, schema, extra))

    def deploy_logged(self, commit, schema=21, extra=None):
        """workflow 처럼 --log/--result 로 실행. (stdout, 서버 비공개 로그, 결과 줄, 명령 로그들) 을 돌려준다."""
        log, result = os.path.join(self.base, 'deploy.log'), os.path.join(self.base, 'result.json')
        done = self.run('deploy', commit, self.tar(commit, schema, extra), '--log', log, '--result', result)
        private = ''
        for folder, _, files in os.walk(self.root + '/var/lib/metainc/naver-deploy'):
            for name in files:
                if name.startswith('commands'):
                    with open(os.path.join(folder, name), errors='replace') as handle:
                        private += handle.read()
        return done, read_text(log), read_text(result), private

    def tree(self):
        result = {}
        for folder, children, files in os.walk(self.root):
            children.sort()
            for name in sorted(files) + sorted(children):
                full = os.path.join(folder, name)
                info = os.lstat(full)
                body = b''
                if stat.S_ISREG(info.st_mode):
                    with open(full, 'rb') as handle:
                        body = handle.read()
                result[os.path.relpath(full, self.root)] = (stat.S_IMODE(info.st_mode), hashlib.sha256(body).hexdigest())
        return result

    def running(self, project):
        state = self.load_state()
        rows = [c for c in state['containers'].values() if c.get('project') == project]
        assert len(rows) == 1, rows
        return rows[0]

    def tags(self):
        return {tag for image in self.load_state()['images'].values() for tag in image['tags']}

    def deploy_state(self):
        with open(self.root + '/var/lib/metainc/naver-deploy/state.json') as handle:
            return json.load(handle)


def read_text(path):
    if not os.path.exists(path):
        return ''
    with open(path, errors='replace') as handle:
        return handle.read()


def result_of(done):
    lines = [line for line in done.stdout.decode().splitlines() if line.startswith('NAVER_DEPLOY_RESULT=')]
    return json.loads(lines[-1].split('=', 1)[1]) if lines else {}


class DeployScriptTest(unittest.TestCase):
    def setUp(self):
        self.base = tempfile.mkdtemp(prefix='naver-deploy-test-')
        self.host = FakeHost(self.base)
        self.original_units = {name: self.host.read('/etc/systemd/system/' + name)
                               for name in ('metainc-naver-engine.service', 'metainc-naver-relay.service')}

    def tearDown(self):
        shutil.rmtree(self.base)

    def output(self, done):
        return done.stdout.decode('utf-8', 'replace')

    def assertExit(self, done, code):
        self.assertEqual(done.returncode, code, self.output(done)[-4000:])

    def index(self, calls, wanted, start=0):
        for number in range(start, len(calls)):
            if calls[number][:len(wanted)] == wanted:
                return number
        self.fail('call not found: %s' % wanted)

    def assert_previous_running(self):
        for name in ('engine', 'relay'):
            unit = 'metainc-naver-%s.service' % name
            self.assertEqual(self.host.read('/etc/systemd/system/' + unit), self.original_units[unit])
            container = self.host.running('naver-' + name)
            self.assertTrue(container['running'])
            self.assertEqual(container['image'], self.host.old_images[name])
            self.assertIn('metainc/naver-%s:%s' % (name, C0), self.host.tags())
        units = self.host.load_state()['units']
        self.assertEqual(units['metainc-naver-engine.service']['active'], 'active')
        self.assertEqual(units['metainc-naver-relay.service']['active'], 'active')

    def assert_untouched_secrets(self):
        self.assertEqual(self.host.read('/etc/metainc/naver-engine/runtime.env'), RUNTIME_ENV_BODY)
        self.assertEqual(self.host.read('/etc/nginx/nginx.conf'), 'user www-data;\n')
        self.assertEqual(self.host.read('/etc/systemd/system/metainc-naver-erp-tunnel.service'), TUNNEL_UNIT_BODY)
        self.assertEqual(self.host.read(COMPANION), '{"services":{"naver-engine":{}}}\n')
        self.assertFalse(any(call[0] == 'sqlite3' for call in self.host.calls()))
        self.assertEqual(self.host.read('/etc/tmpfiles.d/metainc-naver-preview.conf').count(CANARY_TMPFILES), 1)

    # ── 1. 정상 배포 ──
    def test_happy_deploy(self):
        db_before = self.host.read('/var/lib/metainc/naver-engine/engine.db')
        done = self.host.deploy(C1)
        self.assertExit(done, 0)
        result = result_of(done)
        self.assertEqual(result['status'], 'DEPLOYED')
        self.assertEqual(result['previous_commit'], C0)
        for canary in CANARIES:
            self.assertNotIn(canary, self.output(done))
        for name, count in (('engine', 6), ('relay', 4)):
            body = self.host.read('/etc/systemd/system/metainc-naver-%s.service' % name)
            self.assertEqual(body.count(C1), count)
            self.assertNotIn(C0, body)
            self.assertEqual(body, self.original_units['metainc-naver-%s.service' % name].replace(C0, C1))
            self.assertTrue(self.host.running('naver-' + name)['running'])
            self.assertEqual(self.host.running('naver-' + name)['restarts'], 0)
        self.assertIn(COMPANION, self.host.read('/etc/systemd/system/metainc-naver-engine.service'))
        release = RELEASES + '/naver-' + C1
        self.assertEqual(self.host.read(release + '/preview-engine.override.yml'),
                         'services:\n  naver-engine:\n    image: metainc/naver-engine:%s\n' % C1)
        self.assertIn('NAVER_AUTO_WEB: "on"', self.host.read(release + '/preview-relay.override.yml'))
        self.assertEqual(self.host.read('/var/lib/metainc/naver-engine/engine.db'), db_before)
        self.assertTrue(os.path.isdir(self.host.root + RELEASES + '/naver-' + C0), 'old release must stay')
        self.assertEqual(self.host.deploy_state()['phase'], 'done')
        self.assert_untouched_secrets()

        calls = self.host.calls()
        build = self.index(calls, ['docker', 'build'])
        stop_relay = self.index(calls, ['systemctl', 'stop', 'metainc-naver-relay.service'])
        stop_engine = self.index(calls, ['systemctl', 'stop', 'metainc-naver-engine.service'])
        reload_ = self.index(calls, ['systemctl', 'daemon-reload'])
        create = self.index(calls, ['docker', 'compose'], reload_)
        start_engine = self.index(calls, ['systemctl', 'start', 'metainc-naver-engine.service'])
        start_relay = self.index(calls, ['systemctl', 'start', 'metainc-naver-relay.service'])
        self.assertTrue(build < stop_relay < stop_engine < reload_ < create < start_engine < start_relay)
        self.assertFalse([c for c in calls if c[0] == 'cp' and any('engine.db' in a for a in c)])  # 원본 cp 없음
        backups = os.listdir(self.host.root + '/var/backups/metainc/naver-deploy-db')
        self.assertEqual(len(backups), 1)
        # 정지 상태에서 구성원마다 이름.gz 로 압축 복사한다(engine.db, engine.db-wal).
        self.assertEqual(sorted(os.listdir(self.host.root + '/var/backups/metainc/naver-deploy-db/' + backups[0])),
                         ['engine.db-wal.gz', 'engine.db.gz', 'manifest.json'])
        # 라벨 없는 옛 이미지는 컨테이너를 시작하지 않고 store.py 만 복사해 스키마를 읽었다.
        self.index(calls, ['docker', 'create', '--network', 'none'])
        runs = [c for c in calls if c[:2] == ['docker', 'run']]
        self.assertEqual(len(runs), 1)  # check-config 전용 격리 컨테이너 하나

    # ── 2. 헬스 실패 → 자동 복원 ──
    def test_health_failure_restores_previous(self):
        self.host.set(health_fail=[C1])
        done = self.host.deploy(C1)
        self.assertExit(done, 2)
        self.assertEqual(result_of(done)['status'], 'DEPLOY_FAILED_RESTORED')
        self.assertIn('engine=503', self.output(done))
        self.assert_previous_running()
        self.assertEqual(self.host.deploy_state()['phase'], 'restored')
        self.assert_untouched_secrets()

    def test_crash_loop_during_hold_restores(self):
        self.host.set(flap=[C1])
        done = self.host.run('deploy', C1, self.host.tar(C1), NAVER_DEPLOY_HOLD_SECONDS='3')
        self.assertExit(done, 2)
        self.assertIn('재시작 감지', self.output(done))
        self.assert_previous_running()

    def test_restore_failure_stops_both(self):
        self.host.set(health_fail=[C1, C0])
        done = self.host.deploy(C1)
        self.assertExit(done, 4)
        self.assertEqual(result_of(done)['status'], 'RESTORE_FAILED')
        units = self.host.load_state()['units']
        self.assertEqual(units['metainc-naver-engine.service']['active'], 'inactive')
        self.assertEqual(units['metainc-naver-relay.service']['active'], 'inactive')
        self.assertEqual(self.host.deploy_state()['phase'], 'restore_failed')
        self.assertEqual(result_of(done)['services_stopped_confirmed'], 'true')
        # unit 파일과 이미지 태그는 직전 판으로 되돌려져 있다.
        for name, body in self.original_units.items():
            self.assertEqual(self.host.read('/etc/systemd/system/' + name), body)

    # ── 3. 시작 전 거부(아무것도 안 바뀜) ──
    def assert_refused_without_change(self, done, before, code=10):
        self.assertExit(done, code)
        calls = self.host.calls()
        self.assertFalse(any(c[0] == 'systemctl' and c[1] in MUTATING_SYSTEMCTL for c in calls), calls)
        self.assertFalse(any(c[:2] == ['docker', 'compose'] and 'up' in c for c in calls))
        for name, body in self.original_units.items():
            self.assertEqual(self.host.read('/etc/systemd/system/' + name), body)
        after = self.host.tree()
        changed = {k for k in set(before) | set(after) if before.get(k) != after.get(k)
                   and not k.startswith(('var/lib/metainc/naver-deploy', 'srv/metainc/ad-deploy-staging/releases/naver-'
                                         + C1))}
        self.assertEqual(changed, set())

    def test_schema_change_refused(self):
        before = self.host.tree()
        done = self.host.deploy(C1, schema=22)
        self.assert_refused_without_change(done, before)
        self.assertIn('SCHEMA_CHANGED', self.output(done))
        self.assertFalse(any(c[:2] == ['docker', 'build'] for c in self.host.calls()))

    def test_execution_enabled_refused(self):
        self.host.set(env_by_commit={C1: {'NAVER_ENGINE_EXECUTION_ENABLED': 'true'}})
        before = self.host.tree()
        done = self.host.deploy(C1)
        self.assert_refused_without_change(done, before)
        self.assertIn('EXECUTION_ENABLED', self.output(done))

    def test_unknown_layout_refused(self):
        path = '/etc/systemd/system/metainc-naver-engine.service'
        self.host.file(path, self.host.read(path).replace('--abort-on-container-exit ', ''))
        self.original_units['metainc-naver-engine.service'] = self.host.read(path)
        before = self.host.tree()
        done = self.host.deploy(C1)
        self.assert_refused_without_change(done, before)
        self.assertIn('LAYOUT', self.output(done))
        self.assertFalse(any(c[:2] == ['docker', 'build'] for c in self.host.calls()))

    def test_archive_out_of_scope_refused(self):
        before = self.host.tree()
        done = self.host.deploy(C1, extra={'backend/app/main.py': '# legacy app\n'})
        self.assert_refused_without_change(done, before)
        self.assertIn('ARCHIVE', self.output(done))

    def test_build_failure_refused_before_stop(self):
        self.host.set(build_fail='relay')
        before = self.host.tree()
        done = self.host.deploy(C1)
        self.assert_refused_without_change(done, before)
        self.assertEqual(self.host.deploy_state()['phase'], 'aborted_before_stop')

    # ── 4. inspect 는 읽기만 한다 ──
    def test_inspect_is_read_only(self):
        before = self.host.tree()
        done = self.host.run('inspect')
        self.assertExit(done, 0)
        after = self.host.tree()
        self.assertEqual(before, after)
        calls = self.host.calls()
        self.assertTrue(calls)
        for call in calls:
            tool, args = call[0], call[1:]
            self.assertNotIn(tool, ('cp', 'sqlite3', 'flock'), call)
            if tool == 'systemctl':
                self.assertIn(args[0], ('show', '--version'), call)  # systemctl cat(원문)도 쓰지 않는다
            if tool == 'docker':
                self.assertFalse(args[0] in MUTATING_DOCKER, call)
                if args[0] == 'compose':
                    self.assertEqual(args[1:], ['version', '--short'], call)
        lines = self.output(done).splitlines()
        self.assertEqual(len(lines), 1)
        report = json.loads(lines[0].split('NAVER_DEPLOY_INSPECT=', 1)[1])
        shape = report['unit_shapes']['engine']
        self.assertTrue(shape['shape_ok'])
        self.assertEqual(shape['commit'], C0)
        self.assertEqual(shape['companion'], COMPANION)
        self.assertEqual(shape['commit_count'], 6)
        self.assertEqual(shape['environment_lines'], 2)
        self.assertEqual(report['current_release']['schema_version'], 21)
        self.assertEqual(report['current_release']['overrides']['relay']['image'], 'metainc/naver-relay:' + C0)
        self.assertIn('services.naver-relay.environment.NAVER_FAKE_OVERRIDE_TOKEN',
                      report['current_release']['overrides']['relay']['keys'])  # 이름만, 값은 없음
        self.assertEqual(report['tmpfiles_conf'], {'readable': True, 'other_lines': 1,
                                                   'directories': [['/run/metainc', '0755', 'root', 'root']]})
        self.assertIn('engine.db', [e['name'] for e in report['data_dir']['entries']])
        engine = report['containers']['naver-engine'][0]
        self.assertIn('execution=false', engine['switches'])
        self.assertEqual(engine['labels']['other_label_count'], 1)
        self.assertEqual(report['units']['metainc-naver-erp-tunnel.service']['ActiveState'], 'active')
        for key in ('units', 'tmpfiles_conf', 'releases', 'images', 'disk', 'id', 'tools', 'deploy_state'):
            self.assertIn(key, report)

    # ── 1(P1). 공개 출력에 원문·비밀값이 섞이지 않는다 ──
    def test_inspect_prints_no_raw_text_or_canary(self):
        done = self.host.run('inspect')
        self.assertExit(done, 0)
        out = self.output(done)
        for canary in CANARIES:
            self.assertNotIn(canary, out)
        for raw in ('Environment=', 'ExecStart=', 'NAVER_AUTO_WEB: "on"', 'TUNNEL_TOKEN', 'vendor.secret'):
            self.assertNotIn(raw, out)

    def assert_no_canary(self, *texts):
        for text in texts:
            for canary in CANARIES:
                self.assertNotIn(canary, text)

    def test_deploy_outputs_and_private_logs_have_no_canary(self):
        done, log, result, private = self.host.deploy_logged(C1)
        self.assertExit(done, 0)
        self.assertEqual(self.output(done), '')  # --log 일 때 표준출력은 비어 있다
        self.assertEqual(json.loads(result)['status'], 'DEPLOYED')
        calls = read_text(os.path.join(self.host.bin, 'calls.log'))
        self.assert_no_canary(log, result, private, calls)

    # ── 2(P1). 빌드·compose 원문 stderr 는 비공개 명령 로그에만 ──
    def test_build_stderr_stays_private(self):
        canary = 'canary-private-build-stderr-1234'
        self.host.set(build_fail='engine', build_stderr=canary)
        done, log, result, private = self.host.deploy_logged(C1)
        self.assertExit(done, 10)
        self.assertEqual(json.loads(result)['reason'], 'BUILD_FAILED')
        self.assertIn(canary, private)
        for public in (self.output(done), result, log):
            self.assertNotIn(canary, public)

    def test_compose_and_check_stderr_stay_private(self):
        canaries = ('canary-compose-stderr-5678', 'canary-check-stderr-9abc')
        self.host.set(compose_stderr=canaries[0], check_stderr=canaries[1])
        done, log, result, private = self.host.deploy_logged(C1)
        self.assertExit(done, 0)
        for canary in canaries:
            self.assertIn(canary, private)
            for public in (self.output(done), result, log):
                self.assertNotIn(canary, public)

    def test_result_line_is_fixed_format(self):
        done = self.host.deploy(C1, schema=22)
        result = result_of(done)
        self.assertEqual(set(result), {
            'database_opened_by_deploy', 'db_backup', 'downtime_seconds', 'exit_code', 'health_codes', 'health_status',
            'message', 'mode', 'new_commit', 'new_engine_image', 'new_relay_image', 'phase', 'previous_commit',
            'previous_engine_image', 'previous_relay_image', 'reason', 'runtime_env_changed_by_deploy',
            'schema_current', 'schema_new', 'services_stopped_confirmed', 'switches', 'status', 'warnings'})
        self.assertEqual((result['reason'], result['schema_current'], result['schema_new']), ('SCHEMA_CHANGED', '21', '22'))
        self.assertEqual(result['message'], '시작 전 거부. 서비스는 그대로')

    # ── 3(P1). check-config 컨테이너에는 운영 mount 가 없다 ──
    def test_check_config_container_has_no_production_mounts(self):
        done = self.host.deploy(C1)
        self.assertExit(done, 0)
        runs = [c for c in self.host.calls() if c[:2] == ['docker', 'run']]
        self.assertEqual(len(runs), 1)
        args = runs[0][2:]
        for flag in ('-v', '--volume', '--mount', '--volumes-from', '--env-file', '--privileged'):
            self.assertNotIn(flag, args)
        joined = ' '.join(args)
        for path in PRODUCTION_PATHS:
            self.assertNotIn(path, joined)
        for pair in (['--network', 'none'], ['--user', '10001:10001'], ['--cap-drop', 'ALL']):
            self.assertIn(pair, [args[i:i + 2] for i in range(len(args) - 1)])
        self.assertIn('--read-only', args)
        tmpfs = [args[i + 1] for i, a in enumerate(args) if a == '--tmpfs']
        self.assertEqual([t.split(':')[0] for t in tmpfs], ['/tmp', '/var/lib/naver-engine'])
        env_names = [args[i + 1] for i, a in enumerate(args) if a == '-e']
        self.assertIn('NAVER_AUTO_TOKEN_SECRET', env_names)  # 이름만 넘기고 값은 명령줄에 없다
        self.assertTrue(all('=' not in name for name in env_names))
        self.assertNotIn(CANARY_RUNTIME, joined)
        self.assertEqual(args[-5:], ['python', '-B', '-m', 'naver_runtime', 'check-config'])
        self.assertRegex(args[-6], r'^sha256:[0-9a-f]{64}$')

    # ── 4(P1). 관제 설정 묶음(mount·user·restart·서비스 목록)이 바뀌면 멈추기 전에 거부 ──
    def test_compose_shape_changes_refused(self):
        for change in ('data_source', 'restart', 'extra_service'):
            with self.subTest(change=change):
                self.host.set(shape_change={C1: change})
                self.host.clear_calls()
                before = self.host.tree()
                done = self.host.deploy(C1)
                self.assert_refused_without_change(done, before)
                self.assertEqual(result_of(done)['reason'], 'CONFIG_SHAPE_CHANGED')
        self.host.set(shape_change={})
        self.assertExit(self.host.deploy(C1), 0)

    # ── 5(P2). 유효 스위치 보존: 현재 false 인 inventory 가 새 판에서 true 가 되면 거부 ──
    def test_runtime_flag_change_refused(self):
        self.host.set(env_by_commit={C1: {'NAVER_ENGINE_INVENTORY_ENABLED': 'true'}})
        before = self.host.tree()
        done = self.host.deploy(C1)
        self.assert_refused_without_change(done, before)
        result = result_of(done)
        self.assertEqual(result['reason'], 'FLAGS_CHANGED')
        self.assertIn('inventory=false', result['switches'])

    def test_switches_recorded_and_kept_after_restore(self):
        self.host.set(health_fail=[C1])
        done = self.host.deploy(C1)
        self.assertExit(done, 2)
        self.assertIn('inventory=false', self.host.deploy_state()['switches'])
        env = self.host.running('naver-engine')['env']
        self.assertIn('NAVER_ENGINE_INVENTORY_ENABLED=false', env)

    # ── 6. 복원 실패 시 정지가 실제로 확인됐는지 따로 보고 ──
    def test_restore_failure_reports_unconfirmed_stop(self):
        self.host.set(stop_noop=['metainc-naver-relay.service'])
        done = self.host.deploy(C1)
        self.assertExit(done, 4)
        result = result_of(done)
        self.assertEqual((result['status'], result['services_stopped_confirmed']), ('RESTORE_FAILED', 'false'))
        self.assertEqual(self.host.deploy_state()['stopped_confirmed'], 'false')

    # ── 5. 동시 실행 방지 ──
    def test_lock_conflict(self):
        folder = self.host.root + '/var/lib/metainc/naver-deploy'
        os.makedirs(folder)
        with open(folder + '/lock', 'a') as handle:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
            before = self.host.tree()
            done = self.host.deploy(C1)
        self.assertExit(done, 11)
        self.assertEqual(result_of(done)['status'], 'LOCKED')
        outside = lambda tree: {k: v for k, v in tree.items() if not k.startswith('var/lib/metainc/naver-deploy')}
        self.assertEqual(outside(before), outside(self.host.tree()))
        self.assertFalse(os.path.exists(folder + '/state.json'))
        self.assertFalse(any(c[0] in ('docker', 'systemctl') for c in self.host.calls()))

    # ── 6. 중단된 실행(SSH 끊김·재부팅 대역) → 다음 실행이 기록으로 복원 ──
    def test_interrupted_run_recovered_from_state(self):
        self.host.set(kill_after='start metainc-naver-engine.service')
        done = self.host.deploy(C1)
        self.assertEqual(done.returncode, -9, self.output(done)[-3000:])
        self.assertEqual(self.host.deploy_state()['phase'], 'starting')
        self.assertIn(C1, self.host.read('/etc/systemd/system/metainc-naver-engine.service'))
        self.host.set(kill_after=None)
        self.host.clear_calls()
        done = self.host.deploy(C2)
        self.assertExit(done, 3)
        self.assertEqual(result_of(done)['status'], 'RECOVERED_INTERRUPTED_RUN')
        self.assert_previous_running()
        self.assertEqual(self.host.deploy_state()['phase'], 'restored')
        self.assertFalse(any(c[:2] == ['docker', 'build'] for c in self.host.calls()))
        # 복원 뒤 다시 실행하면 정상 배포된다.
        done = self.host.deploy(C2)
        self.assertExit(done, 0)
        self.assertIn(C2, self.host.read('/etc/systemd/system/metainc-naver-relay.service'))

    # ── 7. 이미지 정리: 최근 3개·현재·직전은 남긴다 ──
    def test_old_tags_pruned_keep_three(self):
        for commit in (C1, C2, C3, C4):
            done = self.host.deploy(commit)
            self.assertExit(done, 0)
        tags = self.host.tags()
        for commit in (C2, C3, C4):
            self.assertIn('metainc/naver-engine:' + commit, tags)
            self.assertIn('metainc/naver-relay:' + commit, tags)
        for commit in (C0, C1):
            self.assertNotIn('metainc/naver-engine:' + commit, tags)
        self.assertIn('metainc/naver-engine:local-review', tags)  # 이 장치 기록에 없는 태그는 안 건드린다
        # 두 번째 배포부터는 이미지 라벨로 스키마를 읽는다(create 없음).
        self.assertEqual(sum(1 for c in self.host.calls() if c[:2] == ['docker', 'create']), 1)
        backups = os.listdir(self.host.root + '/var/backups/metainc/naver-deploy-db')
        self.assertEqual(len(backups), 1)  # 보관 1벌

    def test_existing_identical_release_dir_is_reused(self):
        release = self.host.root + RELEASES + '/naver-' + C1
        os.makedirs(release)
        for name, body in source_files(C1, 21).items():
            self.host.file(RELEASES + '/naver-' + C1 + '/' + name, body)
        self.host.file(RELEASES + '/naver-' + C1 + '/naver_engine/tests/test_x.py', '# old executor kept tests\n')
        done = self.host.deploy(C1)
        self.assertExit(done, 0)
        self.assertIn('기존 release 폴더 재사용', self.output(done))

    def test_existing_different_release_dir_refused(self):
        self.host.file(RELEASES + '/naver-' + C1 + '/naver_engine/store.py', 'SCHEMA_VERSION = 21  # other\n')
        before = self.host.tree()
        done = self.host.deploy(C1)
        self.assert_refused_without_change(done, before)
        self.assertIn('RELEASE_DIR_DIFFERS', self.output(done))

    # ── 공간 예산·DB 사본 1벌 ──
    def test_prebuild_disk_refusal_creates_nothing(self):
        before_tags = self.host.tags()
        before = self.host.tree()
        # 700MB: DB 사본 예산(약 268MB)은 넘지만 빌드 예산(지금 두 이미지 Size 합 600MB)까지 더하면 모자란다.
        done = self.host.run('deploy', C1, self.host.tar(C1), NAVER_DEPLOY_FAKE_FREE_BYTES='700000000')
        self.assert_refused_without_change(done, before)
        self.assertEqual(result_of(done)['reason'], 'DISK_PREBUILD')
        self.assertFalse(os.path.exists(self.host.root + RELEASES + '/naver-' + C1))
        self.assertEqual(self.host.tags(), before_tags)
        self.assertFalse(any(c[:2] == ['docker', 'build'] for c in self.host.calls()))

    def test_single_cold_copy_replaced_only_after_verification(self):
        folder = self.host.root + '/var/backups/metainc/naver-deploy-db'
        self.assertExit(self.host.deploy(C1), 0)
        first = os.listdir(folder)
        self.assertEqual(len(first), 1)
        with open(os.path.join(folder, first[0], 'manifest.json')) as handle:
            manifest = json.load(handle)
        self.assertEqual((manifest['version'], manifest['purpose'], sorted(manifest['files'])),
                         (3, 'pre-deploy', ['engine.db', 'engine.db-wal']))
        self.assertRegex(manifest['files']['engine.db']['sha256'], r'^[0-9a-f]{64}$')
        self.assertEqual(manifest['files']['engine.db']['stored'], 'gzip')
        # 다음 배포에서 압축본을 푼 내용이 원본과 다르면(검증 실패) 새 사본만 버리고 직전 사본은 남긴 채 복원한다.
        done = self.host.run('deploy', C2, self.host.tar(C2), NAVER_DEPLOY_FAKE_COPY_CORRUPT='engine.db')
        self.assertExit(done, 2)
        self.assertEqual(result_of(done)['reason'], 'DB_COPY')
        self.assertEqual(os.listdir(folder), first)
        # 정상 복사면 새 사본 검증 뒤 직전 사본이 지워져 1벌만 남는다.
        self.assertExit(self.host.deploy(C2), 0)
        second = os.listdir(folder)
        self.assertEqual(len(second), 1)
        self.assertNotEqual(second, first)

    # ── cleanup-plan / cleanup ──
    def add_cleanup_fixture(self):
        """정리 대상 판단용 가짜 이력: 지울 판 OLD1·OLD2, fallback, 정지 컨테이너가 쓰는 OLD3,
        다른 naver unit 이 release 경로를 가리키는 OLD4, 다른 앱 이미지."""
        state = self.host.load_state()
        for commit in (OLD1, OLD2, OLD3, OLD4, FALLBACK):
            for name in ('engine', 'relay'):
                identity = 'sha256:' + hashlib.sha256(('%s-%s' % (commit, name)).encode()).hexdigest()
                state['images'][identity] = {'tags': ['metainc/naver-%s:%s' % (name, commit)], 'user': '10001:10001',
                                             'labels': {'metainc.naver.preview.source': commit}, 'schema': 21,
                                             'size': 250000000, 'unique': 40000000}
            for name, body in source_files(commit, 21).items():
                self.host.file(RELEASES + '/naver-' + commit + '/' + name, body)
        state['images']['sha256:' + 'e' * 64] = {'tags': ['other/app:1'], 'user': '0:0', 'labels': {}, 'schema': 0}
        old3 = 'sha256:' + hashlib.sha256(('%s-engine' % OLD3).encode()).hexdigest()
        state['containers']['c' * 64] = {'project': 'other-app', 'image': old3, 'running': False, 'pid': 0,
                                         'started': '', 'restarts': 0, 'user': '10001:10001', 'env': []}
        self.host.state = state
        self.host.save_state()
        self.host.file('/etc/systemd/system/naver-product-export.service',
                       '[Service]\nExecStart=/usr/bin/true ' + RELEASES + '/naver-' + OLD4 + '/x\n')
        os.makedirs(self.host.root + '/srv/metainc/ad-deploy-staging/receipts', exist_ok=True)
        self.host.file('/srv/metainc/ad-deploy-staging/receipts/preview-%s.json' % OLD1, '{}')

    def plan(self):
        done = self.host.run('cleanup-plan')
        self.assertExit(done, 0)
        lines = self.output(done).splitlines()
        self.assertEqual(len(lines), 1)
        return json.loads(lines[0].split('NAVER_DEPLOY_CLEANUP_PLAN=', 1)[1])

    def test_cleanup_plan_excludes_protected_items(self):
        self.add_cleanup_fixture()
        before = self.host.tree()
        self.host.clear_calls()
        plan = self.plan()
        self.assertEqual(before, self.host.tree())  # 읽기 전용
        for call in self.host.calls():
            self.assertFalse(call[0] == 'docker' and call[1] in MUTATING_DOCKER + ('image',) and 'rm' in call[1:3], call)
            self.assertFalse(call[0] == 'systemctl' and call[1] in MUTATING_SYSTEMCTL, call)
        refs = {c['ref'] for c in plan['candidates']}
        expected = {'metainc/naver-%s:%s' % (n, c) for n in ('engine', 'relay') for c in (OLD1, OLD2, OLD4)}
        expected |= {'metainc/naver-relay:' + OLD3}  # 같은 판이라도 컨테이너가 쓰지 않는 relay 태그는 후보
        expected |= {RELEASES + '/naver-' + c for c in (OLD1, OLD2, OLD3)}
        self.assertEqual(refs, expected)
        for protected in (C0, FALLBACK):
            self.assertFalse(any(protected in ref for ref in refs))
        self.assertIn(OLD4, plan['path_references'])
        self.assertEqual(sorted(plan['kept']['protected_commits']), sorted([C0, FALLBACK]))
        canonical = json.dumps(sorted([c['type'], c['ref'], c['id']] for c in plan['candidates']), separators=(',', ':'))
        self.assertEqual(plan['allowlist_sha256'], hashlib.sha256(canonical.encode()).hexdigest())
        estimate = plan['reclaim_estimate']
        self.assertEqual(estimate['images_unique_bytes_lower_bound'], 7 * 40000000)
        self.assertEqual(estimate['images_size_bytes_upper_bound'], 7 * 250000000)
        self.assertIn('UniqueSize', estimate['method'])
        for canary in CANARIES:
            self.assertNotIn(canary, self.output(self.host.run('cleanup-plan')))

    def test_cleanup_hash_mismatch_refused(self):
        self.add_cleanup_fixture()
        before_tags, before = self.host.tags(), self.host.tree()
        done = self.host.run('cleanup', '0' * 64)
        self.assertExit(done, 10)
        result = json.loads(self.output(done).splitlines()[-1].split('=', 1)[1])
        self.assertEqual(result['status'], 'REFUSED_HASH_MISMATCH')
        self.assertEqual(self.host.tags(), before_tags)
        outside = lambda tree: {k: v for k, v in tree.items() if not k.startswith('var/lib/metainc/naver-deploy')}
        self.assertEqual(outside(before), outside(self.host.tree()))

    def test_cleanup_removes_exactly_the_allowlist(self):
        self.add_cleanup_fixture()
        plan = self.plan()
        before_tags, before = self.host.tags(), self.host.tree()
        done = self.host.run('cleanup', plan['allowlist_sha256'])
        self.assertExit(done, 0)
        result = json.loads(self.output(done).splitlines()[-1].split('=', 1)[1])
        self.assertEqual(result['status'], 'CLEANED')
        listed = {c['ref'] for c in plan['candidates']}
        self.assertEqual(set(result['removed']), listed)
        self.assertEqual(before_tags - self.host.tags(), {r for r in listed if r.startswith('metainc/')})
        after = self.host.tree()
        gone = {k for k in before if k not in after}
        self.assertTrue(gone)
        released = tuple(r.lstrip('/') for r in listed if r.startswith(RELEASES))
        self.assertTrue(all(k.startswith(released) for k in gone), sorted(gone)[:5])
        for kept in (C0, FALLBACK, OLD4):
            self.assertTrue(os.path.isdir(self.host.root + RELEASES + '/naver-' + kept))
        self.assertIn('other/app:1', self.host.tags())
        self.assertIn('metainc/naver-engine:local-review', self.host.tags())
        self.assertIn('metainc/naver-engine:' + OLD3, self.host.tags())
        self.assertTrue(os.path.exists(self.host.root + '/srv/metainc/ad-deploy-staging/receipts/preview-%s.json' % OLD1))
        self.assertTrue(os.path.exists(self.host.root + COMPANION))
        self.assertFalse(any(c[:2] == ['docker', 'system'] and 'prune' in c for c in self.host.calls()))
        self.assertFalse(any('-f' in c or '--force' in c for c in self.host.calls() if c[:3] == ['docker', 'image', 'rm']))
        # 다시 세운 계획에는 남은 후보가 없다.
        self.assertEqual(self.plan()['candidates'], [])

    def test_cleanup_refuses_image_in_use(self):
        self.add_cleanup_fixture()
        plan = self.plan()
        # 계획 뒤 컨테이너가 OLD1 이미지를 쓰기 시작하면 계획 자체가 달라져 거부된다.
        state = self.host.load_state()
        old1 = 'sha256:' + hashlib.sha256(('%s-engine' % OLD1).encode()).hexdigest()
        state['containers']['d' * 64] = {'project': 'other-app', 'image': old1, 'running': True, 'pid': 9,
                                         'started': '', 'restarts': 0, 'user': '10001:10001', 'env': []}
        self.host.state = state
        self.host.save_state()
        done = self.host.run('cleanup', plan['allowlist_sha256'])
        self.assertExit(done, 10)
        self.assertIn('metainc/naver-engine:' + OLD1, self.host.tags())
        # docker 가 지우기 직전에 사용 중이라고 거절하면 그 항목은 refused 로 남기고 강제로 지우지 않는다.
        del state['containers']['d' * 64]
        self.host.state = state
        self.host.save_state()
        plan = self.plan()
        self.host.set(in_use_on_rm=['metainc/naver-relay:' + OLD2])
        done = self.host.run('cleanup', plan['allowlist_sha256'])
        self.assertExit(done, 5)
        result = json.loads(self.output(done).splitlines()[-1].split('=', 1)[1])
        self.assertEqual((result['status'], result['refused']), ('PARTIAL', ['metainc/naver-relay:' + OLD2]))
        self.assertIn('metainc/naver-relay:' + OLD2, self.host.tags())

    def test_cleanup_refused_while_deploy_unfinished(self):
        self.add_cleanup_fixture()
        plan = self.plan()
        self.host.file('/var/lib/metainc/naver-deploy/state.json', '{"phase": "starting"}', 0o600)
        done = self.host.run('cleanup', plan['allowlist_sha256'])
        self.assertExit(done, 10)
        self.assertIn('REFUSED_DEPLOY_NOT_FINISHED', self.output(done))


    # ── 사본 정리 안전성: 링크·예상 밖 항목이면 아무것도 지우지 않고 멈춘다 ──
    def backup_safety_case(self, make):
        folder = self.host.root + '/var/backups/metainc/naver-deploy-db'
        os.makedirs(folder)
        data = self.host.root + '/var/lib/metainc/naver-engine'
        make(folder, data)
        before = self.host.read('/var/lib/metainc/naver-engine/engine.db')
        done = self.host.deploy(C1)
        self.assertNotEqual(done.returncode, 0)
        self.assertExit(done, 2)  # 정지 뒤 단계라 직전 판으로 복원하고 끝난다
        self.assertEqual(result_of(done)['reason'], 'BACKUP_SAFETY')
        self.assertEqual(self.host.read('/var/lib/metainc/naver-engine/engine.db'), before)
        self.assertTrue(os.path.exists(data + '/engine.db-wal'))
        self.assert_previous_running()
        return folder

    def test_symlinked_partial_backup_never_deletes_target(self):
        folder = self.backup_safety_case(
            lambda folder, data: os.symlink(data, os.path.join(folder, '20261030T000000Z-aaaaaaaaaaaa.partial')))
        self.assertTrue(os.path.islink(os.path.join(folder, '20261030T000000Z-aaaaaaaaaaaa.partial')))

    def test_symlinked_completed_backup_refused(self):
        folder = self.backup_safety_case(
            lambda folder, data: os.symlink(data, os.path.join(folder, '20261001T000000Z-bbbbbbbbbbbb')))
        self.assertTrue(os.path.islink(os.path.join(folder, '20261001T000000Z-bbbbbbbbbbbb')))

    # ── gzip 사본(v3): 왕복 복원·v1/v2/v3 혼재 정리·부분본 구분 ──
    def helper_namespace(self):
        with open(SCRIPT) as handle:
            text = handle.read()
        namespace = {'__name__': 'naver_deploy_helper'}
        exec(text.split("PY_HELPER=$(cat <<'PYEOF'\n", 1)[1].split('\nPYEOF', 1)[0], namespace)
        namespace['ROOT'] = self.host.root
        return namespace

    def test_gzip_copy_manifest_alone_restores_every_member(self):
        # 사람 복원 절차(문서): 구성원마다 풀고 manifest 의 size·sha256 과 대조한다.
        import gzip as _gzip
        folder = self.host.root + '/var/backups/metainc/naver-deploy-db'
        originals = {name: self.host.read('/var/lib/metainc/naver-engine/' + name) for name in ('engine.db', 'engine.db-wal')}
        self.assertExit(self.host.deploy(C1), 0)
        copy = os.path.join(folder, os.listdir(folder)[0])
        with open(os.path.join(copy, 'manifest.json')) as handle:
            manifest = json.load(handle)
        work = tempfile.mkdtemp()                                         # 문서 절차: 새 빈 폴더 · 절대 입력 경로
        self.addCleanup(shutil.rmtree, work)
        for name, entry in manifest['files'].items():
            with open(os.path.join(copy, name + '.gz'), 'rb') as handle:
                packed = handle.read()
            self.assertEqual((len(packed), hashlib.sha256(packed).hexdigest()), (entry['gz_size'], entry['gz_sha256']))
            with open(os.path.join(work, name), 'wb') as out:
                done = subprocess.run(['gzip', '-dc', os.path.join(copy, name + '.gz')], stdout=out)
            self.assertEqual(done.returncode, 0, name)
            with open(os.path.join(work, name), 'rb') as handle:
                body = handle.read()
            self.assertEqual((len(body), hashlib.sha256(body).hexdigest()), (entry['size'], entry['sha256']))
            expected = originals[name]
            self.assertEqual(body, expected.encode() if isinstance(expected, str) else expected, name)
            self.assertEqual(_gzip.decompress(packed), body)

    def test_copy_over_time_limit_stops_with_db_copy_and_keeps_previous(self):
        folder = self.host.root + '/var/backups/metainc/naver-deploy-db'
        self.assertExit(self.host.deploy(C1), 0)
        first = os.listdir(folder)
        done = self.host.run('deploy', C2, self.host.tar(C2), NAVER_DEPLOY_FAKE_COPY_SECONDS='-1')
        self.assertExit(done, 2)
        self.assertEqual(result_of(done)['reason'], 'DB_COPY')
        self.assertEqual(os.listdir(folder), first)                     # 직전 사본 그대로, 만들다 만 .copying 없음
        self.assertIn(C1, self.host.read('/etc/systemd/system/metainc-naver-engine.service'))   # 직전 판(C1)으로 복원

    def test_new_gzip_copy_replaces_old_raw_copy_and_keeps_pinned_migration_copy(self):
        folder = self.host.root + '/var/backups/metainc/naver-deploy-db'
        os.makedirs(folder, mode=0o700)
        old = os.path.join(folder, '20261001T000000Z-aaaaaaaaaaaa')         # 예전 원본(v1) 사본
        os.mkdir(old, 0o700)
        v1 = json.dumps({'engine.db': {'size': 7, 'sha256': hashlib.sha256(b'old raw').hexdigest()}}).encode()
        for name, body in (('engine.db', b'old raw'), ('manifest.json', v1)):
            with open(os.path.join(old, name), 'wb') as handle:
                handle.write(body)
        helper = self.helper_namespace()
        purpose = next(iter(helper['MANIFEST_PURPOSES']))
        pinned = os.path.join(folder, '20261002T000000Z-bbbbbbbbbbbb')      # 이관(v2·pinned) 사본
        os.mkdir(pinned, 0o700)
        import gzip as _gzip
        body = _gzip.compress(b'migration raw', mtime=0)
        with open(os.path.join(pinned, 'engine.db.gz'), 'wb') as handle:
            handle.write(body)
        manifest = {'version': 2, 'schema': helper['MANIFEST_PURPOSES'][purpose], 'source_commit': 'b' * 40,
                    'purpose': purpose, 'pinned': True, 'run': '20261002T000000Z-bbbbbbbbbbbb',
                    'files': {'engine.db': {'size': 13, 'sha256': hashlib.sha256(b'migration raw').hexdigest(),
                                            'stored': 'gzip', 'gz_size': len(body),
                                            'gz_sha256': hashlib.sha256(body).hexdigest()}}}
        with open(os.path.join(pinned, 'manifest.json'), 'w') as handle:
            json.dump(manifest, handle)
        self.assertExit(self.host.deploy(C1), 0)
        names = sorted(os.listdir(folder))
        self.assertEqual(len(names), 2)
        self.assertNotIn('20261001T000000Z-aaaaaaaaaaaa', names)         # 예전 원본 사본은 정리
        self.assertIn('20261002T000000Z-bbbbbbbbbbbb', names)            # pin 된 이관 사본은 보존
        new = [n for n in names if n != '20261002T000000Z-bbbbbbbbbbbb'][0]
        self.assertEqual(sorted(os.listdir(os.path.join(folder, new))), ['engine.db-wal.gz', 'engine.db.gz', 'manifest.json'])

    def test_unfinished_copying_folder_is_cleaned_but_migration_partial_is_kept(self):
        folder = self.host.root + '/var/backups/metainc/naver-deploy-db'
        os.makedirs(folder, mode=0o700)
        copying = os.path.join(folder, '20261001T000000Z-cccccccccccc.copying')
        migration_partial = os.path.join(folder, '20261002T000000Z-dddddddddddd.partial')
        for path, children in ((copying, ('engine.db.gz', 'engine.db-wal.gz.partial')),
                               (migration_partial, ('engine.db.gz.partial',))):
            os.mkdir(path, 0o700)
            for child in children:
                with open(os.path.join(path, child), 'wb') as handle:
                    handle.write(b'x')
        self.assertExit(self.host.deploy(C1), 0)
        self.assertFalse(os.path.exists(copying))                         # 지난 배포가 만들다 만 압축 사본은 정리
        self.assertTrue(os.path.isdir(migration_partial))                 # 이관 압축 부분본은 사람 확인까지 보존

    def broken_newest_case(self, damage):
        # 가장 새 완성 v3 사본이 망가졌으면(압축본 없음·잘림) 정상 이전 사본을 지우지 않고 BACKUP_SAFETY 로 멈춘다.
        folder = self.host.root + '/var/backups/metainc/naver-deploy-db'
        self.assertExit(self.host.deploy(C1), 0)
        good = os.listdir(folder)[0]
        broken = os.path.join(folder, '20991231T000000Z-ffffffffffff')
        shutil.copytree(os.path.join(folder, good), broken)
        damage(broken)
        done = self.host.deploy(C2)
        self.assertExit(done, 2)
        self.assertEqual(result_of(done)['reason'], 'BACKUP_SAFETY')
        self.assertIn(good, os.listdir(folder))
        self.assertIn(C1, self.host.read('/etc/systemd/system/metainc-naver-engine.service'))   # 직전 판(C1)으로 복원

    def test_v3_copy_with_manifest_only_never_prunes_the_good_previous_copy(self):
        self.broken_newest_case(lambda broken: [os.unlink(os.path.join(broken, n)) for n in os.listdir(broken)
                                                if n.endswith('.gz')])

    def test_v3_copy_with_truncated_gzip_never_prunes_the_good_previous_copy(self):
        def truncate(broken):
            with open(os.path.join(broken, 'engine.db.gz'), 'r+b') as handle:
                handle.truncate(1)
        self.broken_newest_case(truncate)

    def test_completed_copy_with_unreadable_manifest_never_prunes_the_good_previous_copy(self):
        def damage(broken):
            for name in os.listdir(broken):
                os.unlink(os.path.join(broken, name))
            with open(os.path.join(broken, 'manifest.json'), 'w') as handle:
                handle.write('{"version":3,')                             # JSON 자체가 잘림 · gzip 없음
        self.broken_newest_case(damage)

    @staticmethod
    def write_children(path, children):
        os.mkdir(path, 0o700)
        for name, body in children.items():
            with open(os.path.join(path, name), 'wb') as handle:
                handle.write(body)

    def test_shared_prune_refuses_completed_copy_matching_no_format(self):
        # 이관 경로가 쓰는 expect 없는 공용 정리도 v1·v2·v3 어느 형식과도 맞지 않는 완성 사본이 있으면 아무것도 지우지 않는다.
        helper = self.helper_namespace()
        v1 = lambda body, size=None: json.dumps({'engine.db': {'size': len(body) if size is None else size,
                                                               'sha256': hashlib.sha256(body).hexdigest()}}).encode()
        cases = {'truncated_manifest': {'manifest.json': b'{"version":3,'},
                 'raw_without_manifest': {'engine.db': b'raw'},
                 'raw_size_differs': {'engine.db': b'raw', 'manifest.json': v1(b'raw', size=4)},
                 'raw_extra_member': {'engine.db': b'raw', 'engine.db-wal': b'w', 'manifest.json': v1(b'raw')},
                 'versioned_raw': {'engine.db': b'raw', 'manifest.json': b'{"version": 1, "engine.db": {}}'},
                 'v2_gz_size_differs': self.v2_children(helper, actual=b'x', declared_gz_size=55)}
        for kind, children in cases.items():
            with self.subTest(kind), tempfile.TemporaryDirectory() as folder:
                good = os.path.join(folder, '20261001T000000Z-aaaaaaaaaaaa')
                self.write_children(good, {'engine.db': b'old', 'manifest.json': v1(b'old')})
                self.write_children(os.path.join(folder, '20261002T000000Z-bbbbbbbbbbbb'), children)
                with contextlib.redirect_stdout(io.StringIO()), self.assertRaises(helper['Refuse']):
                    helper['backup_prune'](folder, '1')
                self.assertTrue(os.path.isdir(good))
        with tempfile.TemporaryDirectory() as folder:                    # 대조군: 정상 v1 둘이면 오래된 것만 지운다
            for name, body in (('20261001T000000Z-aaaaaaaaaaaa', b'old'), ('20261002T000000Z-bbbbbbbbbbbb', b'new')):
                self.write_children(os.path.join(folder, name), {'engine.db': body, 'manifest.json': v1(body)})
            with contextlib.redirect_stdout(io.StringIO()):
                helper['backup_prune'](folder, '1')
            self.assertEqual(os.listdir(folder), ['20261002T000000Z-bbbbbbbbbbbb'])

    @staticmethod
    def v2_children(helper, actual, declared_gz_size):
        # pin 된 이관 사본(v2) 모양 — 실제 압축본 바이트(actual)와 manifest 의 gz_size 를 따로 정한다.
        import gzip as _gzip
        purpose = next(iter(helper['MANIFEST_PURPOSES']))
        raw = b'migration raw'
        packed = _gzip.compress(raw, mtime=0)
        manifest = {'version': 2, 'schema': helper['MANIFEST_PURPOSES'][purpose], 'source_commit': 'b' * 40,
                    'purpose': purpose, 'pinned': True, 'run': '20261002T000000Z-bbbbbbbbbbbb',
                    'files': {'engine.db': {'size': len(raw), 'sha256': hashlib.sha256(raw).hexdigest(), 'stored': 'gzip',
                                            'gz_size': declared_gz_size, 'gz_sha256': hashlib.sha256(packed).hexdigest()}}}
        return {'engine.db.gz': actual, 'manifest.json': json.dumps(manifest).encode()}

    def test_interrupted_prune_of_completed_copy_is_finished_next_time(self):
        # 검사를 통과해 정리하기로 한 완성 사본은 먼저 .deleting 으로 이름을 바꾼다. 첫 unlink 직후 멈춰도
        # 다음 partial-prune(배포)·backup-prune(이관 경로)이 그 폴더만 마저 지운다.
        helper = self.helper_namespace()
        v1 = lambda body: json.dumps({'engine.db': {'size': len(body), 'sha256': hashlib.sha256(body).hexdigest()},
                                      'engine.db-wal': {'size': 1, 'sha256': hashlib.sha256(b'w').hexdigest()}}).encode()
        old, new = '20261001T000000Z-aaaaaaaaaaaa', '20261002T000000Z-bbbbbbbbbbbb'
        for retry in ('partial_prune', 'backup_prune'):
            with self.subTest(retry), tempfile.TemporaryDirectory() as folder:
                for name, body in ((old, b'old'), (new, b'new')):
                    self.write_children(os.path.join(folder, name),
                                        {'engine.db': body, 'engine.db-wal': b'w', 'manifest.json': v1(body)})
                real, calls = os.unlink, []

                def interrupted(path, *args, **kwargs):
                    calls.append(path)
                    if len(calls) == 2:
                        raise OSError(5, 'injected stop after first unlink')
                    return real(path, *args, **kwargs)
                with mock.patch.object(helper['os'], 'unlink', interrupted), contextlib.redirect_stdout(io.StringIO()), \
                        self.assertRaises(OSError):
                    helper['backup_prune'](folder, '1')
                ino = os.stat(os.path.join(folder, old)).st_ino if os.path.exists(os.path.join(folder, old)) else None
                left = sorted(os.listdir(folder))
                self.assertEqual(len(left), 2)
                self.assertEqual(left[1], new)
                self.assertRegex(left[0], r'^' + old + r'\.deleting-[0-9]+$')                 # 정리 직전 inode 를 이름에 박음
                self.assertIsNone(ino)
                self.assertEqual(int(left[0].rsplit('-', 1)[1]), os.stat(os.path.join(folder, left[0])).st_ino)
                self.assertEqual(len(os.listdir(os.path.join(folder, left[0]))), 2)            # 하나만 지워진 채 멈춤
                with contextlib.redirect_stdout(io.StringIO()):
                    helper[retry](folder) if retry == 'partial_prune' else helper[retry](folder, '1')
                self.assertEqual(os.listdir(folder), [new])
                with open(os.path.join(folder, new, 'engine.db'), 'rb') as handle:
                    self.assertEqual(handle.read(), b'new')

    def test_deleting_folder_resumed_only_for_same_inode_without_pin_or_twin(self):
        # .deleting-<inode> 는 이름의 inode 가 실제와 같고, pin 된 v2 가 아니며, 같은 시각-커밋의 다른 폴더가 없을 때만 마저 지운다.
        helper = self.helper_namespace()
        v1 = json.dumps({'engine.db': {'size': 3, 'sha256': hashlib.sha256(b'new').hexdigest()}}).encode()
        stem, new = '20261001T000000Z-aaaaaaaaaaaa', '20261002T000000Z-bbbbbbbbbbbb'

        def case(kind):
            folder = tempfile.mkdtemp()
            self.addCleanup(shutil.rmtree, folder)
            self.write_children(os.path.join(folder, new), {'engine.db': b'new', 'manifest.json': v1})
            children = {'engine.db': b'old'}
            if kind == 'pinned_v2':
                children = self.v2_children(helper, actual=b'x', declared_gz_size=1)
            staging = os.path.join(folder, 'staging')
            self.write_children(staging, children)
            ino = os.stat(staging).st_ino
            name = '%s.deleting-%d' % (stem, ino + 1 if kind == 'other_inode' else ino)
            os.rename(staging, os.path.join(folder, name))
            if kind == 'twin':
                self.write_children(os.path.join(folder, stem), {'engine.db': b'new', 'manifest.json': v1})
            return folder, name
        for kind in ('other_inode', 'pinned_v2', 'twin'):
            for retry in ('partial_prune', 'backup_prune'):
                with self.subTest(kind=kind, retry=retry):
                    folder, name = case(kind)
                    before = sorted(os.listdir(folder))
                    with contextlib.redirect_stdout(io.StringIO()), self.assertRaises(helper['Refuse']):
                        helper[retry](folder) if retry == 'partial_prune' else helper[retry](folder, '1')
                    self.assertEqual(sorted(os.listdir(folder)), before)
        folder, name = case('same_inode')                                # 대조군: 같은 inode·pin 없음·짝 없음이면 마저 지운다
        with contextlib.redirect_stdout(io.StringIO()):
            helper['partial_prune'](folder)
        self.assertEqual(os.listdir(folder), [new])
        # 활성 이관 pin(released 아님)이 같은 run·copy_dir 를 가리키면 manifest 가 깨져 있어도 지우지 않는다. released 면 정리.
        pins = helper['ROOT'] + helper['MIG_PINS']
        os.makedirs(pins, exist_ok=True)
        for state in ('bound-gz', 'released'):
            for retry in ('partial_prune', 'backup_prune'):
                with self.subTest(pin=state, retry=retry):
                    folder, name = case('same_inode')
                    target = os.path.join(folder, name)
                    for item in os.listdir(target):
                        os.unlink(os.path.join(target, item))
                    import gzip as _gzip
                    with open(os.path.join(target, 'engine.db.gz'), 'wb') as handle:
                        handle.write(_gzip.compress(b'migration raw', mtime=0))
                    with open(os.path.join(target, 'manifest.json'), 'w') as handle:
                        handle.write('{"version": 2,')                   # manifest JSON 만 깨짐
                    with open(os.path.join(pins, stem + '.json'), 'w') as handle:
                        json.dump({'state': state, 'run': stem, 'copy_dir': '/var/backups/metainc/naver-deploy-db/' + stem}, handle)
                    before = sorted(os.listdir(folder))
                    call = (lambda: helper[retry](folder)) if retry == 'partial_prune' else (lambda: helper[retry](folder, '1'))
                    with contextlib.redirect_stdout(io.StringIO()):
                        if state == 'bound-gz':
                            with self.assertRaises(helper['Refuse']):
                                call()
                            self.assertEqual(sorted(os.listdir(folder)), before)
                        else:
                            call()
                            self.assertEqual(os.listdir(folder), [new])
        # pin 폴더를 확인하다 EIO·ENOTDIR 가 나면 없는 것으로 보지 않고 거부한다. 정말 없을 때(absent)만 정리.
        import errno as _errno
        real_lstat = os.lstat
        for injected in (_errno.EIO, _errno.ENOTDIR, None):
            for retry in ('partial_prune', 'backup_prune'):
                with self.subTest(pin_lstat=injected, retry=retry):
                    folder, name = case('same_inode')
                    with open(os.path.join(pins, stem + '.json'), 'w') as handle:
                        json.dump({'state': 'bound-gz', 'run': stem}, handle)
                    if injected is None:
                        shutil.rmtree(pins)

                    def failing(path, *args, **kwargs):
                        if injected is not None and os.fspath(path) == pins:
                            raise OSError(injected, os.strerror(injected))
                        return real_lstat(path, *args, **kwargs)
                    before = sorted(os.listdir(folder))
                    call = (lambda: helper[retry](folder)) if retry == 'partial_prune' else (lambda: helper[retry](folder, '1'))
                    with mock.patch.object(helper['os'], 'lstat', failing), contextlib.redirect_stdout(io.StringIO()):
                        if injected is not None:
                            with self.assertRaises(helper['Refuse']):
                                call()
                            self.assertEqual(sorted(os.listdir(folder)), before)
                        else:
                            call()
                            self.assertEqual(os.listdir(folder), [new])
                    os.makedirs(pins, exist_ok=True)
        shutil.rmtree(pins)
        folder = tempfile.mkdtemp()                                       # 이관이 남긴 다른 이름(.archive-failed)은 짝으로 보지 않는다
        self.addCleanup(shutil.rmtree, folder)
        old_v1 = json.dumps({'engine.db': {'size': 3, 'sha256': hashlib.sha256(b'old').hexdigest()}}).encode()
        self.write_children(os.path.join(folder, stem), {'engine.db': b'old', 'manifest.json': old_v1})
        self.write_children(os.path.join(folder, stem + '.archive-failed'), {'engine.db.gz': b'x'})
        self.write_children(os.path.join(folder, new), {'engine.db': b'new', 'manifest.json': v1})
        with contextlib.redirect_stdout(io.StringIO()):
            helper['backup_prune'](folder, '1')
        self.assertEqual(sorted(os.listdir(folder)), sorted([stem + '.archive-failed', new]))

    def test_completed_copy_named_by_active_pin_is_kept_even_if_manifest_unpinned(self):
        # migrate-accept 는 manifest 를 pinned false 로 바꾼 뒤 pin 을 released 로 쓴다. 그 사이 중단이면 공용 정리가 지우지 않는다.
        helper = self.helper_namespace()
        pins = helper['ROOT'] + helper['MIG_PINS']
        run, new = '20261001T000000Z-aaaaaaaaaaaa', '20261002T000000Z-bbbbbbbbbbbb'
        v1 = json.dumps({'engine.db': {'size': 3, 'sha256': hashlib.sha256(b'new').hexdigest()}}).encode()
        import gzip as _gzip
        packed = _gzip.compress(b'migration raw', mtime=0)
        for state in ('bound-gz', 'released'):
            with self.subTest(pin=state):
                folder = tempfile.mkdtemp()
                self.addCleanup(shutil.rmtree, folder)
                children = self.v2_children(helper, actual=packed, declared_gz_size=len(packed))
                value = json.loads(children['manifest.json'])
                value.update(pinned=False, run=run)
                children['manifest.json'] = json.dumps(value).encode()
                self.write_children(os.path.join(folder, run), children)
                self.write_children(os.path.join(folder, new), {'engine.db': b'new', 'manifest.json': v1})
                os.makedirs(pins, exist_ok=True)
                with open(os.path.join(pins, run + '.json'), 'w') as handle:
                    json.dump({'state': state, 'run': run, 'copy_dir': '/var/backups/metainc/naver-deploy-db/' + run}, handle)
                with contextlib.redirect_stdout(io.StringIO()):
                    helper['backup_prune'](folder, '1')
                expected = sorted([run, new]) if state == 'bound-gz' else [new]
                self.assertEqual(sorted(os.listdir(folder)), expected)
                shutil.rmtree(pins)

    def make_v3_copy(self, helper, folder, name, deadline=None):
        data = self.host.root + '/var/lib/metainc/naver-engine'
        target = os.path.join(folder, name + '.copying')
        os.mkdir(target, 0o700)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            helper['gz_copy'](data, target, str(time.monotonic() + 600) if deadline is None else deadline,
                              'engine.db', 'engine.db-wal')
        os.rename(target, os.path.join(folder, name))
        return out.getvalue().split('manifest_sha256=')[1].strip()

    def test_prune_refuses_manifest_changed_after_copy_and_keeps_previous(self):
        folder = self.host.root + '/var/backups/metainc/naver-deploy-db'
        self.assertExit(self.host.deploy(C1), 0)
        good = os.listdir(folder)[0]
        helper = self.helper_namespace()
        new = '20991231T000000Z-ffffffffffff'
        sha = self.make_v3_copy(helper, folder, new)
        path = os.path.join(folder, new, 'manifest.json')
        with open(path) as handle:
            text = handle.read()
        raw = json.loads(text)['files']['engine.db']['sha256']
        with open(path, 'w') as handle:                                   # 원본 sha256 한 자리만 바꿈(같은 길이)
            handle.write(text.replace(raw, raw[:-1] + ('1' if raw[-1] == '0' else '0')))
        with contextlib.redirect_stdout(io.StringIO()), self.assertRaises(helper['Refuse']) as caught:
            helper['backup_prune'](folder, '1', new, sha, str(time.monotonic() + 600))
        self.assertIn('manifest', str(caught.exception))
        self.assertEqual(sorted(os.listdir(folder)), sorted([good, new]))
        with open(path, 'w') as handle:                                   # 대조군: 만든 그대로면 직전 사본을 지운다
            handle.write(text)
        with contextlib.redirect_stdout(io.StringIO()):
            helper['backup_prune'](folder, '1', new, sha, str(time.monotonic() + 600))
        self.assertEqual(os.listdir(folder), [new])

    def test_copy_deadline_is_checked_after_last_fsync(self):
        # 마지막 압축본 해시·manifest fsync 까지 끝난 뒤 시계가 상한을 넘었어도 성공으로 내지 않는다(DB_COPY).
        helper = self.helper_namespace()
        folder = self.host.root + '/var/backups/metainc/naver-deploy-db'
        os.makedirs(folder, mode=0o700)
        clock = [0.0]
        real = helper['fsync_folder']

        def slow_fsync_folder(path):
            real(path)
            clock[0] = helper['COPY_SECONDS'] + 1.0
        with mock.patch.object(helper['time'], 'monotonic', lambda: clock[0]), \
                mock.patch.dict(helper, {'fsync_folder': slow_fsync_folder}), self.assertRaises(helper['Refuse']) as caught:
            self.make_v3_copy(helper, folder, '20991231T000000Z-ffffffffffff', deadline=str(float(helper['COPY_SECONDS'])))
        self.assertIn('DB_COPY', str(caught.exception))

    def test_post_publish_verify_over_deadline_keeps_both_copies(self):
        folder = self.host.root + '/var/backups/metainc/naver-deploy-db'
        self.assertExit(self.host.deploy(C1), 0)
        good = os.listdir(folder)[0]
        helper = self.helper_namespace()
        new = '20991231T000000Z-ffffffffffff'
        sha = self.make_v3_copy(helper, folder, new)
        with contextlib.redirect_stdout(io.StringIO()), self.assertRaises(helper['Refuse']) as caught:
            helper['backup_prune'](folder, '1', new, sha, str(time.monotonic() - 1))
        self.assertIn('BACKUP_SAFETY', str(caught.exception))
        self.assertEqual(sorted(os.listdir(folder)), sorted([good, new]))

    def test_gzip_copy_with_unexpected_child_or_bad_manifest_refused(self):
        def make(folder, data):
            target = os.path.join(folder, '20261001T000000Z-eeeeeeeeeeee')
            os.mkdir(target)
            for name in ('engine.db.gz', 'engine.db'):                    # v3 모양에 원본 파일이 섞임
                with open(os.path.join(target, name), 'wb') as handle:
                    handle.write(b'x')
            with open(os.path.join(target, 'manifest.json'), 'w') as handle:
                json.dump({'version': 3, 'purpose': 'pre-deploy', 'files': {'engine.db': {
                    'size': 1, 'sha256': 'a' * 64, 'stored': 'gzip', 'gz_size': 1, 'gz_sha256': 'b' * 64}}}, handle)
        folder = self.backup_safety_case(make)
        self.assertTrue(os.path.exists(os.path.join(folder, '20261001T000000Z-eeeeeeeeeeee', 'engine.db')))

    def test_backup_with_unexpected_child_refused(self):
        def make(folder, data):
            target = os.path.join(folder, '20261001T000000Z-cccccccccccc')
            os.makedirs(os.path.join(target, 'nested'))
            with open(os.path.join(target, 'engine.db'), 'w') as handle:
                handle.write('old copy')
        folder = self.backup_safety_case(make)
        self.assertTrue(os.path.isdir(os.path.join(folder, '20261001T000000Z-cccccccccccc', 'nested')))
        self.assertTrue(os.path.exists(os.path.join(folder, '20261001T000000Z-cccccccccccc', 'engine.db')))

    # ── 정리: 항목마다 지우기 직전 다시 확인 ──
    def test_cleanup_refuses_release_referenced_after_approval(self):
        self.add_cleanup_fixture()
        plan = self.plan()
        # 첫 release(OLD1)가 지워진 뒤에야 OLD2 를 쓰는 새 naver service 가 생긴다.
        self.host.set(late_unit={'path': '/etc/systemd/system/naver-late.service',
                                 'when_missing': RELEASES + '/naver-' + OLD1,
                                 'body': '[Service]\nExecStart=/usr/bin/python3 ' + RELEASES + '/naver-' + OLD2 + '/naver_runtime/__main__.py\n'})
        done = self.host.run('cleanup', plan['allowlist_sha256'])
        self.assertExit(done, 5)
        result = json.loads(self.output(done).splitlines()[-1].split('=', 1)[1])
        self.assertEqual(result['status'], 'PARTIAL')
        self.assertIn(RELEASES + '/naver-' + OLD2, result['refused'])
        self.assertTrue(os.path.isdir(self.host.root + RELEASES + '/naver-' + OLD2))
        self.assertFalse(os.path.exists(self.host.root + RELEASES + '/naver-' + OLD1))

    def test_cleanup_refuses_retagged_image(self):
        self.add_cleanup_fixture()
        plan = self.plan()
        images = [c['ref'] for c in plan['candidates'] if c['type'] == 'image']
        self.host.set(retag_on_rm={'trigger': images[0], 'retag': images[-1]})
        done = self.host.run('cleanup', plan['allowlist_sha256'])
        self.assertExit(done, 5)
        result = json.loads(self.output(done).splitlines()[-1].split('=', 1)[1])
        self.assertIn(images[-1], result['refused'])
        self.assertIn(images[-1], self.host.tags())  # 다른 ID 로 옮겨진 태그는 지우지 않는다

    def test_cleanup_reads_dropins(self):
        self.add_cleanup_fixture()
        self.host.file('/run/systemd/system/naver-product-export.service.d/override.conf',
                       '[Service]\nExecStart=\nExecStart=/usr/bin/true ' + RELEASES + '/naver-' + OLD1 + '/x\n')
        plan = self.plan()
        refs = {c['ref'] for c in plan['candidates']}
        self.assertNotIn(RELEASES + '/naver-' + OLD1, refs)
        self.assertIn(OLD1, plan['path_references'])

    def test_cleanup_unreadable_dropin_refuses_plan(self):
        if os.geteuid() == 0:
            self.skipTest('root 는 권한 000 파일도 읽는다')
        self.add_cleanup_fixture()
        path = '/etc/systemd/system/naver-product-export.service.d/override.conf'
        self.host.file(path, '[Service]\n', 0o000)
        done = self.host.run('cleanup-plan')
        self.assertNotEqual(done.returncode, 0)
        self.assertNotIn('NAVER_DEPLOY_CLEANUP_PLAN=', self.output(done))
        done = self.host.run('cleanup', 'a' * 64)
        self.assertExit(done, 10)
        self.assertIn('REFUSED_PLAN_FAILED', self.output(done))
        os.chmod(self.host.root + path, 0o644)

    def test_reclaim_lower_bound_skips_ids_kept_by_alias(self):
        self.add_cleanup_fixture()
        state = self.host.load_state()
        old1 = 'sha256:' + hashlib.sha256(('%s-engine' % OLD1).encode()).hexdigest()
        state['images'][old1]['tags'].append('other/app:alias')
        self.host.state = state
        self.host.save_state()
        estimate = self.plan()['reclaim_estimate']
        self.assertEqual(estimate['image_ids_kept_by_other_refs'], 1)
        self.assertEqual(estimate['images_unique_bytes_lower_bound'], 6 * 40000000)
        self.assertIn('per unique image ID', estimate['method'])


    # ── 승인한 (dev, inode) 와 실제로 지우는 폴더를 fd 로 묶는다(바꿔치기 경합) ──
    def run_cleanup_in_process(self, plan, patches):
        """helper 를 이 프로세스에서 실행해 os.open/os.stat 직전에 폴더 바꿔치기를 끼워 넣는다(가짜 루트 안에서만)."""
        with open(SCRIPT) as handle:
            text = handle.read()
        source = text.split("PY_HELPER=$(cat <<'PYEOF'\n", 1)[1].split('\nPYEOF', 1)[0]
        namespace = {'__name__': 'naver_deploy_helper'}
        exec(source, namespace)
        namespace['ROOT'] = self.host.root
        env = {'PATH': self.host.bin + ':' + os.path.dirname(sys.executable) + ':/usr/bin:/bin:/usr/sbin:/sbin'}
        output = io.StringIO()
        code = None
        with mock.patch.dict(os.environ, env), contextlib.ExitStack() as stack:
            for target, replacement in patches:
                stack.enter_context(mock.patch(target, replacement))
            stack.enter_context(contextlib.redirect_stdout(output))
            try:
                namespace['cleanup'](plan['allowlist_sha256'], os.path.join(self.host.base, 'cleanup.log'))
            except SystemExit as error:
                code = error.code
        return code, json.loads(output.getvalue().splitlines()[-1].split('=', 1)[1])

    def swap_fixture(self):
        self.add_cleanup_fixture()
        plan = self.plan()
        target = next(c for c in plan['candidates'] if c['type'] == 'release')
        path = self.host.root + target['ref']
        outside = os.path.join(self.host.base, 'not-approved')
        os.makedirs(outside)
        with open(os.path.join(outside, 'keep.txt'), 'w') as handle:
            handle.write('unapproved data')
        return plan, target, path, outside, os.path.join(self.host.base, 'approved-parked')

    def assert_swap_refused(self, code, result, target, kept_file):
        self.assertEqual(code, 5)
        self.assertEqual(result['status'], 'PARTIAL')
        self.assertIn(target['ref'], result['refused'])
        self.assertNotIn(target['ref'], result['removed'])
        with open(kept_file) as handle:
            self.assertEqual(handle.read(), 'unapproved data')

    def test_release_swapped_before_open_is_refused(self):
        plan, target, path, outside, parked = self.swap_fixture()
        name, real_open, state = os.path.basename(path), os.open, {'done': False}

        def swap_open(file, flags, *args, **kwargs):
            if file == name and flags & os.O_DIRECTORY and kwargs.get('dir_fd') is not None and not state['done']:
                os.rename(path, parked)
                os.rename(outside, path)
                state['done'] = True
            return real_open(file, flags, *args, **kwargs)
        code, result = self.run_cleanup_in_process(plan, [('os.open', swap_open)])
        self.assertTrue(state['done'])
        self.assert_swap_refused(code, result, target, os.path.join(path, 'keep.txt'))
        self.assertTrue(os.path.isdir(os.path.join(parked, 'naver_engine')))  # 승인 폴더도 손대지 않았다

    def test_release_swapped_before_final_rmdir_is_refused(self):
        plan, target, path, outside, parked = self.swap_fixture()
        name, real_stat, state = os.path.basename(path), os.stat, {'done': False}

        def swap_stat(file, *args, **kwargs):
            if (file == name and kwargs.get('dir_fd') is not None and not state['done']
                    and os.path.isdir(path) and not os.listdir(path)):
                os.rename(path, parked)
                os.rename(outside, path)
                state['done'] = True
            return real_stat(file, *args, **kwargs)
        code, result = self.run_cleanup_in_process(plan, [('os.stat', swap_stat)])
        self.assertTrue(state['done'])
        self.assert_swap_refused(code, result, target, os.path.join(path, 'keep.txt'))

    def test_child_dir_swapped_during_recursion_is_refused(self):
        plan, target, path, outside, parked = self.swap_fixture()
        child = os.path.join(path, 'naver_engine')
        real_open, state = os.open, {'done': False}

        def swap_open(file, flags, *args, **kwargs):
            if file == 'naver_engine' and kwargs.get('dir_fd') is not None and not state['done'] and os.path.isdir(child):
                os.rename(child, parked)
                os.rename(outside, child)
                state['done'] = True
            return real_open(file, flags, *args, **kwargs)
        code, result = self.run_cleanup_in_process(plan, [('os.open', swap_open)])
        self.assertTrue(state['done'])
        self.assert_swap_refused(code, result, target, os.path.join(child, 'keep.txt'))

    # ── systemctl show 출력 계약: 필수 속성이 없으면 모르는 배치로 거부 ──
    def test_incomplete_systemctl_show_refuses_plan(self):
        self.add_cleanup_fixture()
        external = '/opt/review-systemd/dropin.conf'
        self.host.file(external, '[Service]\nExecStart=/usr/bin/true ' + RELEASES + '/naver-' + OLD2 + '/x\n')
        state = self.host.load_state()
        state['units']['metainc-naver-engine.service']['dropins'] = external
        self.host.state = state
        self.host.save_state()
        plan = self.plan()  # 정상 응답: show 로만 알 수 있는 drop-in 도 보호한다
        self.assertNotIn(RELEASES + '/naver-' + OLD2, {c['ref'] for c in plan['candidates']})
        self.assertIn(OLD2, plan['path_references'])
        command = os.path.join(self.host.bin, 'systemctl')
        with open(command) as handle:
            original = handle.read()
        for label, body in (('empty-rc0', 'sys.exit(0)'),
                            ('missing-loadstate', 'print("FragmentPath=\\nDropInPaths="); sys.exit(0)'),
                            ('duplicate', 'print("FragmentPath=\\nDropInPaths=\\nDropInPaths=\\nLoadState=loaded"); sys.exit(0)')):
            with self.subTest(label=label):
                with open(command, 'w') as handle:
                    handle.write('#!%s\nimport sys\nif sys.argv[1:2] == ["show"] and "LoadState" in " ".join(sys.argv):\n    %s\n'
                                 % (sys.executable, body) + original.split('\n', 1)[1])
                os.chmod(command, 0o755)
                done = self.host.run('cleanup-plan')
                self.assertNotEqual(done.returncode, 0)
                self.assertNotIn('NAVER_DEPLOY_CLEANUP_PLAN=', self.output(done))
                done = self.host.run('cleanup', plan['allowlist_sha256'])
                self.assertExit(done, 10)
                self.assertIn('REFUSED_PLAN_FAILED', self.output(done))
        with open(command, 'w') as handle:
            handle.write(original)


    # ── disk-usage: 읽기 전용 사용처 분석 ──
    def add_disk_fixture(self):
        self.host.file('/proc/self/mountinfo',
                       '22 1 253:1 / / rw,relatime shared:1 - ext4 /dev/vda1 rw\n'
                       '23 22 0:21 / /run rw,nosuid - tmpfs tmpfs rw\n'
                       '24 22 0:50 / /var/lib/docker/overlay2/abc/merged rw - overlay overlay rw\n'
                       '25 22 0:4 / /proc rw - proc proc rw\n')
        blobs = {'/var/lib/docker/overlay2/l1/diff/blob': 300000, '/var/lib/containerd/io.containerd.content/blob': 500000,
                 '/var/lib/docker/buildkit/cache/blob': 200000, '/var/lib/docker/volumes/v1/blob': 50000,
                 '/var/lib/metainc/other-app/data.db': 120000, '/srv/metainc/other-service/app.bin': 90000,
                 '/srv/metainc/ad-deploy-staging/receipts/r.json': 1000, '/root/logic-analysis-deploy/app.py': 70000,
                 '/usr/lib/libbig.so': 400000, '/var/log/journal/system.journal': 150000,
                 '/var/cache/apt/archives/pkg.deb': 80000, '/var/backups/dpkg.status.0': 5000,
                 '/var/backups/metainc/other-backup/dump.gz': 60000, '/tmp/scratch/file': 1000,
                 '/home/someone/notes.txt': 2000}
        for path, size in blobs.items():
            self.host.file(path, 'x' * size)
        # 깊이 5 아래 파일 이름에 비밀값을 넣어 두어도 나오면 안 된다.
        self.host.file('/root/logic-analysis-deploy/sub/deeper/' + CANARY_RUNTIME + '.txt', CANARY_UNIT)
        self.host.file('/root/logic-analysis-deploy/.env', 'API_KEY=' + CANARY_RUNTIME + '\n')

    def disk_usage(self, **env):
        done = self.host.run('disk-usage', NAVER_SECRET_ENV=CANARY_RUNTIME, **env)
        self.assertExit(done, 0)
        lines = self.output(done).splitlines()
        self.assertEqual(len(lines), 1)  # 고정 형식 한 줄
        self.assertTrue(lines[0].startswith('NAVER_DEPLOY_DISK_USAGE={'))
        return done, json.loads(lines[0].split('=', 1)[1])

    def test_disk_usage_is_read_only_single_line(self):
        self.add_disk_fixture()
        before = self.host.tree()
        done, report = self.disk_usage()
        self.assertEqual(before, self.host.tree())
        self.assertFalse(os.path.exists(self.host.root + '/var/lib/metainc/naver-deploy'))  # 잠금·기록 없음
        for call in self.host.calls():
            tool, args = call[0], call[1:]
            self.assertIn(tool, ('docker', 'du', 'journalctl'), call)
            if tool == 'docker':
                self.assertIn(args[:2], (['info', '--format'], ['system', 'df'], ['image', 'ls'], ['image', 'inspect']), call)
                self.assertNotIn('prune', args)
            if tool == 'journalctl':
                self.assertEqual(args, ['--disk-usage'])
            if tool == 'du':
                self.assertIn('-x', args)
        self.assertEqual(report['errors'], [])
        self.assertEqual([f['mountpoint'] for f in report['filesystems']], ['/'])  # tmpfs·overlay·proc 제외
        self.assertTrue(all(isinstance(f['total_bytes'], int) for f in report['filesystems']))
        self.assertEqual(report['journal']['bytes'], 24 * 1024 ** 2)
        docker = report['docker']
        self.assertEqual(docker['info']['docker_root_dir'], '/var/lib/docker')
        self.assertTrue(docker['info']['containerd_snapshotter'])
        self.assertEqual(docker['build_cache']['size_bytes'], 1100000000)
        repos = {r['repository']: r for r in docker['images_by_repository']}
        self.assertEqual(repos['metainc/naver-engine']['owner'], 'naver')
        self.assertEqual(repos['metainc/naver-engine']['tags'], 2)

    def test_disk_usage_owner_classification(self):
        self.add_disk_fixture()
        _, report = self.disk_usage()
        owners = {}
        for root in report['du']['roots'].values():
            for row in root['top']:
                owners[row['path']] = row['owner']
        expected = {'/var/lib/metainc/naver-engine': 'naver', '/var/lib/metainc/other-app': 'other_apps',
                    '/srv/metainc/ad-deploy-staging': 'naver', '/srv/metainc/other-service': 'other_apps',
                    '/root/logic-analysis-deploy': 'other_apps', '/var/lib/docker/overlay2': 'docker_internal',
                    '/var/lib/docker/buildkit': 'docker_internal', '/var/lib/docker/volumes': 'docker_internal',
                    '/var/lib/containerd': 'docker_internal', '/usr/lib': 'os', '/var/log/journal': 'os',
                    '/var/cache': 'os', '/var/backups/metainc/naver-engine': 'naver',
                    '/var/backups/metainc/other-backup': 'backups', '/var/lib': 'mixed', '/srv': 'mixed'}
        for path, owner in expected.items():
            self.assertEqual(owners.get(path), owner, path)
        by_owner = report['du']['by_owner_overall']
        for owner in ('naver', 'other_apps', 'docker_internal', 'os', 'backups'):
            self.assertGreater(by_owner.get(owner, 0), 0, owner)
        root_fs = [f for f in report['du']['filesystems'] if f['mountpoint'] == '/'][0]
        self.assertEqual(sum(root_fs['by_owner'].values()), root_fs['scanned_total_bytes'])  # 겹치지 않는 분할
        self.assertEqual(root_fs['scanned_total_bytes'], report['du']['roots']['/']['bytes'])
        self.assertTrue(root_fs['consistent'])

    def test_disk_usage_prints_no_secrets_or_deep_names(self):
        self.add_disk_fixture()
        done, report = self.disk_usage()
        text = self.output(done)
        for canary in CANARIES + ('canary-proxy-secret', 'host-canary-name'):
            self.assertNotIn(canary, text)
        paths = [row['path'] for root in report['du']['roots'].values() for row in root['top']]
        self.assertTrue(all(p.count('/') <= 4 for p in paths), paths)  # 깊이 4 까지의 폴더만
        self.assertFalse(any(p.endswith(('.txt', '.env', '.db', '.json')) for p in paths))

    def test_disk_usage_failures_become_null_with_reason(self):
        self.add_disk_fixture()
        for config, component, reason in ((dict(du_fail=True), 'du', 'exit_1'),
                                          (dict(du_sleep=3), 'du', 'timeout'),
                                          (dict(docker_fail=True), 'docker_info', 'exit_1'),
                                          (dict(journal_fail=True), 'journal', 'exit_1')):
            with self.subTest(config=config):
                self.host.config = {'root': self.host.root, 'extra_labels': {'vendor.secret': CANARY_LABEL}}
                self.host.set(**config)
                _, report = self.disk_usage(NAVER_DEPLOY_DU_TIMEOUT='1')
                self.assertIn({'component': component, 'reason': reason},
                              [{k: e[k] for k in ('component', 'reason')} for e in report['errors']])
                if component == 'du':
                    # 실패한 FS 의 뿌리는 0 이 아니라 null + 그 FS 상태·사유로 남는다.
                    self.assertTrue(report['du']['roots'])
                    for root in report['du']['roots'].values():
                        self.assertEqual((root['bytes'], root['filesystem'], root['reason']), (None, '/', reason))
                        self.assertEqual(root['status'], 'timeout' if reason == 'timeout' else 'failed')
                    self.assertEqual(report['du']['incomplete'], ['/'])
                if component == 'docker_info':
                    self.assertIsNone(report['docker']['info'])
                    self.assertIsNone(report['docker']['system_df'])
                if component == 'journal':
                    self.assertIsNone(report['journal']['bytes'])
        self.host.config = {'root': self.host.root, 'extra_labels': {'vendor.secret': CANARY_LABEL}}
        self.host.set(du_partial=True)
        _, report = self.disk_usage()
        self.assertEqual(report['du']['filesystems'][0]['status'], 'partial')  # 권한 오류여도 받은 만큼 쓰고 표시한다
        self.assertEqual(report['du']['incomplete'], ['/'])
        self.assertIn('/var', report['du']['roots'])


    # ── disk-usage 집계: 파일시스템별 장부 ──
    def run_disk_usage_in_process(self, table, trees, statuses=None):
        """helper 를 이 프로세스에서 실행하고 mount 표·du 결과만 합성 값으로 바꾼다(가짜 루트 안, 서버 없음)."""
        with open(SCRIPT) as handle:
            text = handle.read()
        source = text.split("PY_HELPER=$(cat <<'PYEOF'\n", 1)[1].split('\nPYEOF', 1)[0]
        namespace = {'__name__': 'naver_deploy_helper'}
        exec(source, namespace)
        namespace['ROOT'] = self.host.root
        calls = []

        def fake_du(path, timeout, max_depth=4):
            calls.append((path, max_depth))
            return (statuses or {}).get(path, 'ok'), dict(trees.get(path, {}))
        namespace['mount_table'] = lambda errors: [
            {'mountpoint': row[0], 'fstype': 'ext4', 'device': row[1], 'fs_root': row[2] if len(row) > 2 else '/',
             'total_bytes': 10 ** 9, 'used_bytes': 10 ** 6, 'avail_bytes': 10 ** 8} for row in table]
        namespace['du_tree'] = fake_du
        namespace['docker_usage'] = lambda errors: {}
        namespace['timed'] = lambda *a, **k: ('ok', 'Archived and active journals take up 1.0M in the file system.')
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            namespace['disk_usage']()
        lines = output.getvalue().splitlines()
        self.assertEqual(len(lines), 1)
        report = json.loads(lines[0].split('=', 1)[1])
        for fs in report['du']['filesystems']:
            if fs.get('scanned_total_bytes') is not None:
                self.assertEqual(sum(fs['by_owner'].values()), fs['scanned_total_bytes'], fs['mountpoint'])
        self.assertEqual(sum(report['du']['by_owner_overall'].values()), report['du']['overall_scanned_total_bytes'])
        return calls, report

    def test_disk_usage_scans_nested_filesystems(self):
        calls, report = self.run_disk_usage_in_process(
            [('/', 1), ('/var', 2), ('/var/lib', 3)],
            {'/': {'/': 10, '/var': 0}, '/var': {'/var': 20, '/var/lib': 0},
             '/var/lib': {'/var/lib': 300, '/var/lib/docker': 300}})
        self.assertEqual(sorted(path for path, _ in calls), ['/', '/var', '/var/lib'])
        self.assertEqual(dict(calls), {'/': 4, '/var': 3, '/var/lib': 2})  # 절대 깊이 4 까지
        statuses = {f['mountpoint']: f['status'] for f in report['du']['filesystems']}
        self.assertEqual(statuses, {'/': 'scanned', '/var': 'scanned', '/var/lib': 'scanned'})
        self.assertEqual(report['du']['by_owner_overall'].get('docker_internal'), 300)
        self.assertEqual(report['du']['overall_scanned_total_bytes'], 330)

    def test_disk_usage_keeps_separate_filesystem_ledgers(self):
        calls, report = self.run_disk_usage_in_process(
            [('/', 1), ('/var', 2), ('/srv-bind', 1)],
            {'/': {'/': 100, '/var': 0, '/usr': 100}, '/var': {'/var': 200, '/var/log': 200}})
        rows = {f['mountpoint']: f for f in report['du']['filesystems']}
        self.assertEqual(rows['/srv-bind']['status'], 'skipped_duplicate_device')
        self.assertEqual(rows['/']['scanned_total_bytes'], 100)
        self.assertEqual(rows['/var']['scanned_total_bytes'], 200)
        self.assertEqual(rows['/']['by_owner'], {'os': 100, 'mixed': 0})
        self.assertEqual(rows['/var']['by_owner'], {'os': 200})
        self.assertEqual(report['du']['overall_scanned_total_bytes'], 300)
        self.assertEqual(report['du']['roots']['/var']['bytes'], 200)
        self.assertEqual(report['du']['roots']['/var']['filesystem'], '/var')
        listed = {r['path']: r for r in report['du']['roots']['/']['top']}
        self.assertEqual((listed['/var']['bytes'], listed['/var']['filesystem']), (200, '/var'))

    def test_disk_usage_splits_to_owner_rule_boundary(self):
        _, report = self.run_disk_usage_in_process(
            [('/', 1)], {'/': {'/': 100, '/opt': 100, '/opt/metainc': 100, '/opt/metainc/naver-service': 100}})
        by_owner = report['du']['by_owner_overall']
        self.assertEqual(by_owner.get('naver'), 100)
        self.assertEqual(by_owner.get('other_apps', 0), 0)

    def test_disk_usage_marks_inconsistent_ledger(self):
        _, report = self.run_disk_usage_in_process([('/', 1)], {'/': {'/': 100, '/usr': 150}})
        root = report['du']['filesystems'][0]
        self.assertFalse(root['consistent'])
        self.assertEqual(root['inconsistencies'], [{'path': '/', 'reason': 'children_exceed_parent', 'excess_bytes': 50}])
        self.assertEqual(root['by_owner'], {'inconsistent_remainder': -50, 'os': 150})  # 0 으로 덮지 않는다


    def test_disk_usage_statvfs_failure_stays_in_coverage(self):
        self.add_disk_fixture()
        with open(self.host.root + '/proc/self/mountinfo', 'a') as handle:
            handle.write('30 22 253:9 / /independent-missing-disk rw - ext4 /dev/vdb rw\n')
        _, report = self.disk_usage()
        self.assertIn({'component': 'filesystems', 'path': '/independent-missing-disk', 'reason': 'statvfs_failed'},
                      report['errors'])
        rows = {r['mountpoint']: r for r in report['du']['filesystems']}
        self.assertEqual(rows['/independent-missing-disk']['status'], 'failed')
        self.assertEqual(rows['/independent-missing-disk']['statvfs_error'], 'statvfs_failed')
        self.assertIn('/independent-missing-disk', report['du']['incomplete'])
        self.assertIn({'mountpoint': '/independent-missing-disk', 'fstype': 'ext4', 'device': '253:9',
                       'error': 'statvfs_failed'}, report['filesystems'])
        self.assertEqual(rows['/']['status'], 'scanned')

    def test_disk_usage_prefers_full_filesystem_mount_over_subset_bind(self):
        table = [('/', 1, '/'), ('/data', 2, '/subset'), ('/mnt/storage', 2, '/')]
        trees = {'/': {'/': 10}, '/data': {'/data': 30, '/data/subfolder': 30},
                 '/mnt/storage': {'/mnt/storage': 300, '/mnt/storage/subset': 30, '/mnt/storage/other': 270}}
        for order in itertools.permutations(table):
            with self.subTest(order=[row[0] for row in order]):
                calls, report = self.run_disk_usage_in_process(list(order), trees)
                self.assertEqual(sorted(path for path, _ in calls), ['/', '/mnt/storage'])
                self.assertEqual(report['du']['overall_scanned_total_bytes'], 310)
                self.assertEqual(report['du']['incomplete'], [])
                rows = {r['mountpoint']: r for r in report['du']['filesystems']}
                self.assertEqual((rows['/data']['status'], rows['/data']['fs_root'], rows['/data']['same_device_as']),
                                 ('skipped_bind_subtree', '/subset', '/mnt/storage'))

    def test_disk_usage_subtree_only_device_is_marked(self):
        table = [('/', 1, '/'), ('/x', 3, '/a'), ('/y', 3, '/a/b'), ('/z', 3, '/c')]
        trees = {'/': {'/': 10}, '/x': {'/x': 50}, '/z': {'/z': 20}}
        for order in itertools.permutations(table):
            with self.subTest(order=[row[0] for row in order]):
                calls, report = self.run_disk_usage_in_process(list(order), trees)
                self.assertEqual(sorted(path for path, _ in calls), ['/', '/x', '/z'])
                rows = {r['mountpoint']: r for r in report['du']['filesystems']}
                self.assertEqual((rows['/x']['status'], rows['/z']['status']), ('subtree_only', 'subtree_only'))
                self.assertEqual(rows['/y']['status'], 'skipped_bind_subtree')
                self.assertEqual(report['du']['incomplete'], ['/x', '/z'])

    def test_disk_usage_failed_filesystem_root_is_null(self):
        _, report = self.run_disk_usage_in_process(
            [('/', 1), ('/var', 2)], {'/': {'/': 100, '/var': 0, '/usr': 100}}, statuses={'/var': 'exit_1'})
        var = report['du']['roots']['/var']
        self.assertEqual((var['bytes'], var['filesystem'], var['status'], var['reason']), (None, '/var', 'failed', 'exit_1'))
        listed = {r['path']: r for r in report['du']['roots']['/']['top']}
        self.assertEqual((listed['/var']['bytes'], listed['/var']['filesystem'], listed['/var']['status']),
                         (None, '/var', 'failed'))
        self.assertIn('/var', report['du']['incomplete'])
        self.assertEqual(report['du']['overall_scanned_total_bytes'], 100)


    def test_disk_usage_keeps_mount_with_escaped_path(self):
        """mountinfo 의 \\040(공백) 경로도 빠지지 않고 argv 로 훑으며, 출력에는 같은 8진 표기로 나온다."""
        self.add_disk_fixture()
        self.host.file('/mnt/data disk/sub/blob', 'x' * 7000)
        with open(self.host.root + '/proc/self/mountinfo', 'a') as handle:
            handle.write('30 22 253:9 / /mnt/data\\040disk rw - ext4 /dev/vdb rw\n')
        self.host.clear_calls()
        _, report = self.disk_usage()
        rows = {r['mountpoint']: r for r in report['du']['filesystems']}
        self.assertIn('/mnt/data\\040disk', rows)
        self.assertEqual(rows['/mnt/data\\040disk']['status'], 'scanned')
        self.assertGreater(rows['/mnt/data\\040disk']['scanned_total_bytes'], 7000)
        self.assertEqual(report['du']['incomplete'], [])
        self.assertEqual(report['errors'], [])
        self.assertIn('/mnt/data\\040disk', [f['mountpoint'] for f in report['filesystems']])
        du_paths = [call[-1] for call in self.host.calls() if call[0] == 'du']
        self.assertIn(self.host.root + '/mnt/data disk', du_paths)  # 셸 없이 argv 하나로 전달
        # Codex 재현: 같은 입력을 mount_table/du_section 에 직접 넣어도 조용히 빠지지 않는다.
        with open(SCRIPT) as handle:
            text = handle.read()
        namespace = {'__name__': 'naver_deploy_helper'}
        exec(text.split("PY_HELPER=$(cat <<'PYEOF'\n", 1)[1].split('\nPYEOF', 1)[0], namespace)
        namespace['ROOT'] = self.host.root
        errors = []
        table = namespace['mount_table'](errors)
        self.assertIn('/mnt/data disk', [row['mountpoint'] for row in table])
        namespace['du_tree'] = lambda path, timeout, max_depth=4: ('ok', {path: 100})
        section = namespace['du_section'](errors, table, 1)
        self.assertIn('/mnt/data disk', [row['mountpoint'] for row in section['filesystems']])
        self.assertEqual(section['overall_scanned_total_bytes'], 200)


class WorkflowConsistencyTest(unittest.TestCase):
    def test_workflow_archive_scope_matches_script(self):
        with open(SCRIPT) as handle:
            script = handle.read()
        exact = set(re.findall(r"'([^']+)'", re.search(r'EXACT = \{(.*?)\}', script, re.S).group(1)))
        prefixes = re.findall(r"'([^']+)'", re.search(r'PREFIXES = \((.*?)\)', script, re.S).group(1))
        with open(os.path.join(os.path.dirname(HERE), 'make-source-archive.sh')) as handle:
            archive = handle.read()
        block = re.search(r'# archive-paths-begin\n(.*?)# archive-paths-end', archive, re.S).group(1)
        listed = re.findall(r"^\s+(\S+) \\$", block, re.M)
        included = {item for item in listed if not item.startswith("':")}
        self.assertEqual(included, exact | {p.rstrip('/') for p in prefixes})

    def test_workflow_guards(self):
        with open(os.path.normpath(WORKFLOW)) as handle:
            workflow = handle.read()
        self.assertIn('group: deploy-logic-analysis', workflow)
        self.assertIn('cancel-in-progress: false', workflow)
        triggers = re.search(r'^on:\n((?:  .*\n|\n)*?)^\S', workflow, re.M).group(1)
        self.assertEqual(re.findall(r'^  (\w+):', triggers, re.M), ['workflow_dispatch'])
        for pin in ('actions/checkout@11d5960a326750d5838078e36cf38b85af677262',
                    'actions/setup-python@a26af69be951a213d495a4c3e4e4022e16d87065',
                    'appleboy/ssh-action@029f5b4aeeeb58fdfe1410a5d17f967dacf36262',
                    'appleboy/scp-action@917f8b81dfc1ccd331fef9e2d61bdc6c8be94634'):
            self.assertIn(pin, workflow)
        for line in workflow.splitlines():
            if 'uses:' in line:
                self.assertRegex(line, r'@[0-9a-f]{40}\b', line)

    def test_workflow_publishes_only_fixed_summaries(self):
        with open(os.path.normpath(WORKFLOW)) as handle:
            workflow = handle.read()
        # 비공개 제품 빌드·설치 원문은 러너 비공개 파일로만 간다.
        build = workflow[workflow.index('docker build --quiet'):]
        build = build[:build.index('|| rc=$?')]
        self.assertIn('> "$RUNNER_TEMP/private/build-$name.log" 2>&1', build)
        self.assertIn('"$@" > "$RUNNER_TEMP/private/$name.log" 2>&1', workflow)
        for command in ('python -m pip install', 'npm install', 'playwright" install'):
            line = [l for l in workflow.splitlines() if command in l][0]
            self.assertTrue(line.strip().startswith('step '), line)
        self.assertIn('product-tests.sh" 2> "$RUNNER_TEMP/private/product-tests.stderr"', workflow)
        # 서버 단계: 서버 로그 원문을 흘리지 않고 결과 한 줄·단계 이름만 낸다.
        ssh = workflow[workflow.index('appleboy/ssh-action'):]
        for forbidden in ('sed -n', 'tail ', 'cat "$work/deploy.log"', 'wc -l < "$work/deploy.log"'):
            self.assertNotIn(forbidden, ssh)
        self.assertIn('out=$(bash "$incoming/naver-deploy.sh" inspect 2>/dev/null)', ssh)
        self.assertIn("grep '^NAVER_DEPLOY_INSPECT={'", ssh)
        self.assertIn("printf 'NAVER_DEPLOY_RESULT=%s\\n' \"$line\"", ssh)
        with open(os.path.join(os.path.dirname(HERE), 'product-tests.sh')) as handle:
            product = handle.read()
        self.assertNotIn("grep -E '^(FAIL|ERROR): ' \"$output_dir/$label.txt\" | head", product)

    def test_product_test_summary_rebuilds_numbers_only(self):
        # unittest 요약 행 원문(OK/FAILED 뒤 임의 문자열)이 공개 요약으로 새지 않는지, 실제 run_suite 를 돌려 확인한다.
        with open(os.path.join(os.path.dirname(HERE), 'product-tests.sh')) as handle:
            product = handle.read()
        func = product[product.index('run_suite() {'):product.index('\n}\n', product.index('run_suite() {')) + 3]
        canary = 'SUMMARY_PRIVATE_CANARY_8842'
        with tempfile.TemporaryDirectory() as tmp:
            fake = os.path.join(tmp, 'bin')
            os.mkdir(fake)
            with open(os.path.join(fake, 'python'), 'w') as handle:
                handle.write('#!/bin/sh\n'
                             f'printf "test_x (m.T) ... ok\\n\\n----\\nRan 3 tests in 0.012s\\n\\nOK {canary}\\n"\n'
                             f'printf "FAILED {canary}\\n"\n'
                             'exit "${FAKE_RC:-0}"\n')
            os.chmod(os.path.join(fake, 'python'), 0o755)
            script = 'set -euo pipefail\nstatus=0\noutput_dir=$1\n' + func + 'run_suite demo -s x\necho "status=$status"\n'
            for rc, word in (('0', '통과'), ('1', '실패')):
                env = dict(os.environ, PATH=fake + os.pathsep + os.environ['PATH'], FAKE_RC=rc)
                out = subprocess.run(['bash', '-c', script, 'bash', tmp], capture_output=True, text=True, env=env, check=True)
                self.assertNotIn(canary, out.stdout + out.stderr)
                self.assertIn(f'demo: {word} · tests=3 · seconds=0.012 · failing=0', out.stdout)
                self.assertIn(f'status={rc}', out.stdout)
                with open(os.path.join(tmp, 'demo.txt')) as handle:
                    self.assertIn(canary, handle.read())

    def test_workflow_cleanup_modes(self):
        with open(os.path.normpath(WORKFLOW)) as handle:
            workflow = handle.read()
        self.assertIn('options: [inspect, deploy, disk-usage, app-inventory, cleanup-plan, cleanup, cleanup-artifacts-plan, cleanup-artifacts, '
                      'migrate-prepare, migrate-rehearse, migrate-plan, migrate-deploy, migrate-continue, migrate-rollback, '
                      'migrate-accept, nginx-plan, nginx-apply]', workflow)
        ssh_part = workflow[workflow.index('appleboy/ssh-action'):]
        self.assertIn('disk-usage 2>/dev/null', ssh_part)
        self.assertIn("grep '^NAVER_DEPLOY_DISK_USAGE={'", ssh_part)
        self.assertIn('allowlist_sha256:', workflow)
        self.assertEqual(workflow.count("\"$ALLOWLIST\" | grep -Eq '^[0-9a-f]{64}$'"), 2)  # test·ship 두 작업 모두 확인
        ssh = workflow[workflow.index('appleboy/ssh-action'):]
        self.assertIn('cleanup "$NSD_ALLOWLIST" 2>/dev/null', ssh)
        self.assertIn('grep "^$prefix={"', ssh)
        # 제품 deploy key 는 deploy 와 원본 묶음이 필요한 이관 모드에서만 쓴다.
        product_modes = "if: contains(fromJSON('[\"deploy\",\"migrate-prepare\",\"migrate-rehearse\",\"migrate-plan\",\"migrate-deploy\",\"nginx-plan\",\"nginx-apply\"]'), inputs.mode)"
        for block in workflow.split('      - name: ')[1:]:
            if 'NAVER_PRODUCT_DEPLOY_KEY' in block:
                self.assertTrue(product_modes in block or "if: startsWith(inputs.mode, 'migrate-') && inputs.migration_id != ''"
                                in block, block[:200])
        for forbidden in ('system prune', 'volume prune', 'builder prune', 'image prune', 'rmi -f', 'image rm -f'):
            self.assertNotIn(forbidden, workflow)
        with open(SCRIPT) as handle:
            script = handle.read()
        for forbidden in ("'prune'", 'system prune', 'volume prune', 'builder prune', "'--force'", "'-f', ref"):
            self.assertNotIn(forbidden, script)

    def test_app_inventory_is_read_only_and_shipped_with_verified_helpers(self):
        with open(os.path.normpath(WORKFLOW)) as handle:
            workflow = handle.read()
        self.assertEqual(workflow.count('inspect|deploy|disk-usage|app-inventory|cleanup-plan|cleanup'), 2)
        for name in ('app_inventory.py', 'nginx_inventory.py'):
            self.assertIn('naver-ship/' + name, workflow)
            self.assertIn('"$incoming/' + name + '"', workflow)
        self.assertIn('NSD_APP_SHA,NSD_NGINX_SHA', workflow)
        ssh = workflow[workflow.index('appleboy/ssh-action'):]
        branch = ssh[ssh.index('if [ "$NSD_MODE" = app-inventory ]; then'):]
        branch = branch[:branch.index('            fi')]
        for check in ('APP_HASH', 'NGINX_HELPER_HASH', 'SCRIPT_HASH'):
            self.assertIn(check, branch)
        self.assertIn("grep '^NAVER_DEPLOY_APP_INVENTORY={'", branch)
        for forbidden in ('source.tar', 'systemd-run', 'docker ', 'install '):
            self.assertNotIn(forbidden, branch)
        with open(SCRIPT) as handle:
            script = handle.read()
        branch = script[script.index('  app-inventory)'):script.index('  cleanup-plan)')]
        self.assertIn('python3 -I -B', branch)
        self.assertNotIn('main_deploy', branch)
        self.assertNotIn('main_cleanup', branch)

    def test_deploy_paths_ignored_by_logic_analysis_deploy(self):
        path = os.path.normpath(os.path.join(os.path.dirname(WORKFLOW), 'deploy.yml'))
        with open(path) as handle:
            body = handle.read()
        self.assertIn("- '.github/workflows/naver-deploy.yml'", body)
        self.assertIn("- 'deploy/naver/**'", body)
        self.assertIn("- '.github/workflows/naver-tools-check.yml'", body)
        # 이 커밋은 deploy.yml 자신도 바꾸므로, 자신도 무시 목록에 있어야 머지가 재배포를 일으키지 않는다.
        self.assertIn("- '.github/workflows/deploy.yml'", body)


if __name__ == '__main__':
    unittest.main()
