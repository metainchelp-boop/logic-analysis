"""Manual-only transport guards, using local shell/synthetic output exclusively."""
import fnmatch
from pathlib import Path
import re
import subprocess
import unittest
from test_content_preflight_workflow import block, steps
from test_naver_send_status import D, CANARY

ROOT = Path(__file__).resolve().parents[3]
PATH = ROOT / '.github/workflows/naver-send-status.yml'
PREFIX = 'NAVER_SEND_STATUS=%s'


class WorkflowTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = PATH.read_text(); cls.parts = steps(cls.text); cls.guard = block(cls.parts[0], 'run')
        cls.run_step = next(p for p in cls.parts if PREFIX in p)

    def probe(self, **overrides):
        env = dict(ACTOR='metainchelp-boop', TRIGGERING_ACTOR='metainchelp-boop', REF='refs/heads/main', ATTEMPT='1',
                   HOST_FINGERPRINT='SHA256:' + 'a' * 43)
        env.update(overrides)
        return subprocess.run(['/bin/bash', '-c', self.guard], env=env, capture_output=True, text=True, timeout=3)

    def test_owner_main_first_attempt_and_host_guards(self):
        self.assertEqual(self.probe().returncode, 0)
        for key, value in [('ACTOR', CANARY), ('TRIGGERING_ACTOR', CANARY), ('REF', 'refs/heads/' + CANARY),
                           ('ATTEMPT', '2'), ('ATTEMPT', ''), ('HOST_FINGERPRINT', ''),
                           ('HOST_FINGERPRINT', 'SHA256:' + 'a' * 43 + '\n' + CANARY)]:
            result = self.probe(**{key: value})
            self.assertNotEqual(result.returncode, 0)
            self.assertNotIn(CANARY, result.stdout + result.stderr)

    def test_only_manual_no_inputs_readonly_and_own_group(self):
        header = self.text.split('\npermissions:', 1)[0]
        self.assertEqual(re.findall(r'^  ([a-z_]+):', header, re.M), ['workflow_dispatch'])
        self.assertNotIn('inputs:', self.text); self.assertIn('contents: read', self.text)
        self.assertIn('group: naver-send-status\n  cancel-in-progress: false', self.text)

    def test_actions_pinned_and_local_checks_before_network(self):
        tests = next(i for i, p in enumerate(self.parts) if 'unittest discover' in p)
        self.assertIn("-p 'test_naver_send_status*.py'", self.parts[tests])
        remote = [i for i, p in enumerate(self.parts) if 'uses: appleboy/' in p]
        self.assertEqual(len(remote), 4); self.assertTrue(all(i > tests for i in remote))
        self.assertIn('persist-credentials: false', self.text)
        self.assertTrue(all(re.fullmatch('[0-9a-f]{40}', x) for x in re.findall(r'uses: [^@\s]+@(\S+)', self.text)))
        for i in remote:
            self.assertIn('fingerprint: ${{ secrets.VPS_HOST_FINGERPRINT }}', self.parts[i])

    def test_one_public_file_hash_bound_and_no_mutating_commands(self):
        ship = next(p for p in self.parts if 'mkdir preflight-ship' in p)
        self.assertIn('sudo chown 0:0 preflight-ship/naver_send_status.py', ship)
        self.assertIn('sudo chmod 644', ship)
        transfer = next(p for p in self.parts if 'uses: appleboy/scp-action@' in p)
        self.assertIn('source: preflight-ship/naver_send_status.py', transfer)
        self.assertIn('overwrite: false', transfer)
        self.assertIn('timeout -k 5s 200s python3 -I -B "$helper" 2>/dev/null', self.run_step)
        self.assertIn('command_timeout: 240s', self.run_step)
        self.assertLess(self.run_step.index('sha256sum "$helper"'), self.run_step.index('timeout -k'))
        self.assertIn('envs: NSS_RUN,NSS_SHA', self.run_step)
        self.assertNotRegex(self.text, r'docker\s+(stop|rm|exec|build|run|restart|kill)|rm\s+-rf|rsync|sqlite3|\.env')
        # 바깥 시한(ssh 240s > timeout 200s) 안에서 helper 자체 시한(180s)과 로그 읽기 시한(150s)이 먼저 끝난다.
        self.assertGreater(200, D.HELPER_SECONDS); self.assertGreater(D.HELPER_SECONDS, D.LOG_SECONDS)

    def test_result_validated_before_print_and_bound_to_exit_code(self):
        run = self.run_step
        self.assertLess(run.index('ns["validate_report"](value)'), run.index("printf '" + PREFIX))
        self.assertIn('sys.stdin.buffer.read(32769)', run)
        self.assertIn('O_NOFOLLOW', run); self.assertIn('st_nlink==1', run)
        self.assertIn('hashlib.sha256(code).hexdigest()==expected', run)
        self.assertIn('rc=="0" and value["status"]=="observed"', run)
        self.assertIn('rc=="2" and value["status"]=="failed"', run)
        self.assertLess(len((ROOT / 'deploy/naver/naver_send_status.py').read_bytes()), 131072)

    def test_fixed_private_exclusive_temp_and_narrow_cleanup(self):
        prepare = next(p for p in self.parts if 'id: prepare_remote' in p)
        self.assertIn('umask 077', prepare); self.assertNotIn('mkdir -p', prepare)
        self.assertIn('mkdir "/tmp/metainc-naver-send-status-$NSS_RUN"', prepare)
        for p in (self.run_step, self.parts[-1]):
            self.assertIn('[ ! -L "$incoming" ]', p)
            self.assertIn('0:700', p); self.assertIn('0:1:644', p)
            self.assertIn('rm -f -- "$helper" 2>/dev/null', p); self.assertIn('rmdir -- "$incoming"', p)
        self.assertIn("if: always() && steps.prepare_remote.outcome == 'success'", self.parts[-1])

    def test_shell_blocks_parse(self):
        for part in self.parts:
            for key in ('run', 'script'):
                if re.search(r'^ +' + key + r': \|$', part, re.M):
                    result = subprocess.run(['/bin/bash', '-n'], input=block(part, key), text=True, capture_output=True, timeout=3)
                    self.assertEqual(result.returncode, 0, result.stderr)

    def test_deploy_excluded_and_pr_ci_paths_include_all(self):
        deploy = (ROOT / '.github/workflows/deploy.yml').read_text()
        ignored = re.findall(r"^      - '([^']+)'", deploy, re.M)
        for name in ['.github/workflows/naver-send-status.yml', 'deploy/naver/naver_send_status.py',
                     'deploy/naver/tests/test_naver_send_status.py', 'deploy/naver/tests/test_naver_send_status_workflow.py',
                     'deploy/naver/NAVER_SEND_STATUS.md']:
            self.assertTrue(any(fnmatch.fnmatchcase(name, p) for p in ignored), name)
        checks = (ROOT / '.github/workflows/naver-tools-check.yml').read_text().split('\n  push:', 1)[0]
        self.assertIn("'.github/workflows/naver-send-status.yml'", checks)


if __name__ == '__main__':
    unittest.main()
