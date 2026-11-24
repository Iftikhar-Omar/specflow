# File: test_studio.py
# Directory: specflow-reference/tests/
import concurrent.futures
import contextlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import studio


class DeskTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name) / 'project'
        self.root.mkdir()
        (self.root / 'tests').mkdir()
        (self.root / 'app.py').write_text('VALUE = 1\n')
        (self.root / 'tests/test_app.py').write_text(
            'import unittest\nfrom app import VALUE\n'
            'class AppTest(unittest.TestCase):\n'
            ' def test_value(self): self.assertGreaterEqual(VALUE, 1)\n')
        self.git('init')
        self.git('add', '.')
        self.git('-c', 'user.name=Test', '-c', 'user.email=test@invalid',
                 '-c', 'commit.gpgsign=false', 'commit', '-m', 'baseline')
        self.d = studio.Desk(self.root, reserve_bytes=0)

    def tearDown(self):
        self.d.close()
        self.temp.cleanup()

    def git(self, *args):
        return studio.run(['git', '-c', 'core.hooksPath=' + str(Path(self.temp.name) / 'no-hooks'), *args], self.root)

    def task(self, **kwargs):
        spec = dict(title='Update value', goal='VALUE becomes 2; existing test still passes',
                    read=['app.py'], write=['app.py'], check='python-tests', depends_on=[])
        spec.update(kwargs)
        return self.d.new_task(spec)

    def get(self, tid):
        return next(t for t in self.d.snapshot()['tasks'] if t['id'] == tid)

    def dispatch(self, tid=None, content='VALUE = 2\n'):
        tid = tid or self.task()
        t = self.get(tid)
        self.d.packet(tid, t['rev'])
        t = self.get(tid)
        packet = json.loads(t['packet'])
        reply = dict(task_id=tid, revision=t['rev'], base_commit=t['base'], changes=[
            dict(path='app.py', expected_sha256=packet['files']['app.py']['sha256'], content=content)])
        return tid, t, reply

    def submit_wait(self, t, reply):
        self.d.submit(t['id'], t['rev'], reply)
        self.d.thread.join(timeout=30)
        self.assertFalse(self.d.thread.is_alive())
        return self.get(t['id'])

    def test_success_keeps_main_unchanged_until_acceptance(self):
        tid, t, reply = self.dispatch()
        t = self.submit_wait(t, reply)
        self.assertEqual(t['status'], 'REVIEW', t['log'])
        self.assertEqual((self.root / 'app.py').read_text(), 'VALUE = 1\n')
        self.d.accept(tid, t['rev'])
        self.assertEqual(self.get(tid)['status'], 'ACCEPTED')
        self.assertEqual((self.root / 'app.py').read_text(), 'VALUE = 2\n')

    def test_failure_keeps_main_unchanged(self):
        tid, t, reply = self.dispatch(content='VALUE = -1\n')
        t = self.submit_wait(t, reply)
        self.assertEqual(t['status'], 'FAILED')
        self.assertEqual((self.root / 'app.py').read_text(), 'VALUE = 1\n')

    def test_empty_changes_rejected(self):
        tid, t, reply = self.dispatch(); reply['changes'] = []
        with self.assertRaises(ValueError): self.d.submit(tid, t['rev'], reply)

    def test_prose_response_rejected(self):
        tid, t, reply = self.dispatch()
        with self.assertRaises(ValueError): self.d.submit(tid, t['rev'], 'looks good')

    def test_stale_task_revision_rejected(self):
        tid, t, reply = self.dispatch()
        self.d.packet(tid, t['rev'])
        with self.assertRaises(studio.Conflict): self.d.submit(tid, t['rev'], reply)

    def test_hash_mismatch_rejected(self):
        tid, t, reply = self.dispatch(); reply['changes'][0]['expected_sha256'] = 'wrong'
        with self.assertRaises(studio.Conflict): self.d.submit(tid, t['rev'], reply)

    def test_out_of_scope_response_rejected(self):
        tid, t, reply = self.dispatch(); reply['changes'][0]['path'] = 'other.py'
        with self.assertRaises(ValueError): self.d.submit(tid, t['rev'], reply)

    def test_duplicate_paths_rejected(self):
        tid, t, reply = self.dispatch(); reply['changes'] *= 2
        with self.assertRaises(ValueError): self.d.submit(tid, t['rev'], reply)

    def test_noop_not_marked_verified(self):
        tid, t, reply = self.dispatch(content='VALUE = 1\n')
        t = self.submit_wait(t, reply)
        self.assertEqual(t['status'], 'FAILED')
        self.assertIn('No-op', t['log'])

    def test_empty_file_content_is_valid_input(self):
        tid = self.task(write=['empty.txt'])
        tid, t, reply = self.dispatch(tid)
        reply['changes'] = [dict(path='empty.txt', expected_sha256=None, content='')]
        t = self.submit_wait(t, reply)
        self.assertEqual(t['status'], 'REVIEW', t['log'])

    def test_write_scope_is_permission_not_required_output(self):
        tid = self.task(write=['app.py', 'optional.txt'])
        tid, t, reply = self.dispatch(tid)
        t = self.submit_wait(t, reply)
        self.assertEqual(t['status'], 'REVIEW', t['log'])

    def test_dirty_main_blocks_dispatch(self):
        tid = self.task(); (self.root / 'app.py').write_text('unsaved work')
        with self.assertRaises(studio.Conflict): self.d.packet(tid, self.get(tid)['rev'])

    def test_changed_head_blocks_submission(self):
        tid, t, reply = self.dispatch()
        self.git('-c', 'user.name=Test', '-c', 'user.email=test@invalid',
                 'commit', '--allow-empty', '-m', 'another revision')
        with self.assertRaises(studio.Conflict): self.d.submit(tid, t['rev'], reply)

    def test_candidate_edit_blocks_acceptance(self):
        tid, t, reply = self.dispatch(); t = self.submit_wait(t, reply)
        (Path(t['candidate']) / 'app.py').write_text('VALUE = 100\n')
        with self.assertRaises(studio.Conflict): self.d.accept(tid, t['rev'])

    def test_concurrent_submission_claims_task_once(self):
        tid, t, reply = self.dispatch()
        def submit():
            try: self.d.submit(tid, t['rev'], reply); return 'started'
            except studio.Conflict: return 'blocked'
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: submit(), range(2)))
        self.assertEqual(sorted(results), ['blocked', 'started'])
        self.d.thread.join(30)

    def test_second_instance_is_refused(self):
        with self.assertRaises(studio.Conflict): studio.Desk(self.root, reserve_bytes=0)

    def test_dependency_blocks_dispatch(self):
        a = self.task(); b = self.task(depends_on=[a])
        with self.assertRaises(studio.Conflict): self.d.packet(b, self.get(b)['rev'])

    def test_restart_marks_inflight_work_blocked(self):
        tid = self.task()
        with self.d.db() as c:
            c.execute("UPDATE tasks SET status='VERIFYING' WHERE id=?", (tid,))
        self.d.close(); self.d = studio.Desk(self.root, reserve_bytes=0)
        self.assertEqual(self.get(tid)['status'], 'BLOCKED')

    def test_progress_export_does_not_overwrite_state_md(self):
        (self.root / 'STATE.md').write_text('Owner guidance')
        self.task()
        self.assertEqual((self.root / 'STATE.md').read_text(), 'Owner guidance')
        self.assertTrue((self.root / '.factory/PROGRESS.md').exists())

    def test_storage_audit_does_not_delete_files(self):
        p = self.d.state / 'build-cache/example'; p.parent.mkdir(); p.write_bytes(b'123')
        report = self.d.disk()
        self.assertEqual(report['groups'][1]['apparent_bytes'], 3)
        self.assertTrue(p.exists())

    def test_readable_history_creates_plain_files_and_index(self):
        saved = self.d.save_history('First readable version')
        folder = Path(saved['path'])
        self.assertEqual((folder / 'files/app.py').read_text(), 'VALUE = 1\n')
        self.assertTrue((self.d.history_dir / 'START-HERE.txt').is_file())
        self.assertEqual(json.loads((folder / 'MANIFEST.json').read_text())['commit'], self.d.head())

    def test_history_copy_never_overwrites_active_source(self):
        saved = self.d.save_history()
        copied = self.d.copy_history(saved['id'])
        self.assertTrue(copied['active_source_unchanged'])
        (Path(copied['path']) / 'app.py').write_text('Changed recovery copy')
        self.assertEqual((self.root / 'app.py').read_text(), 'VALUE = 1\n')

    def test_tampered_history_is_rejected(self):
        saved = self.d.save_history()
        (Path(saved['path']) / 'files/app.py').write_text('tampered')
        with self.assertRaises(studio.Conflict): self.d.copy_history(saved['id'])

    def test_history_can_be_disabled_and_setting_survives_restart(self):
        self.d.set_history(False)
        tid, t, reply = self.dispatch();t = self.submit_wait(t, reply)
        self.d.accept(tid, t['rev'])
        self.assertEqual(self.d.snapshot()['history'], [])
        self.d.close();self.d = studio.Desk(self.root, reserve_bytes=0)
        self.assertFalse(self.d.snapshot()['file_history_enabled'])

    def test_failed_history_export_does_not_unaccept_successful_change(self):
        self.d.history_dir.mkdir()
        tid, t, reply = self.dispatch();t = self.submit_wait(t, reply)
        self.d.accept(tid, t['rev'])
        self.assertEqual(self.get(tid)['status'], 'ACCEPTED')
        self.assertIn('history warning', self.get(tid)['log'])
        self.assertEqual((self.root / 'app.py').read_text(), 'VALUE = 2\n')

    def test_history_includes_binary_assets_exactly(self):
        data = b'\x89PNG\x00\x01example fixture'
        (self.root / 'image.png').write_bytes(data)
        self.git('add', 'image.png')
        self.git('-c', 'user.name=Test', '-c', 'user.email=test@invalid', 'commit', '-m', 'asset')
        saved = self.d.save_history()
        self.assertEqual((Path(saved['path']) / 'files/image.png').read_bytes(), data)

    def test_history_lists_protected_file_omissions(self):
        (self.root / '.env').write_text('EXAMPLE_NOT_A_REAL_KEY=fixture\n')
        self.git('add', '.env')
        self.git('-c', 'user.name=Test', '-c', 'user.email=test@invalid', 'commit', '-m', 'fixture')
        saved = self.d.save_history()
        self.assertTrue(any(x['path'] == '.env' for x in saved['omissions']))
        self.assertFalse((Path(saved['path']) / 'files/.env').exists())

    def test_review_diff_identifies_the_verified_change(self):
        tid, t, reply = self.dispatch();t = self.submit_wait(t, reply)
        diff = self.d.review_diff(tid)
        self.assertIn('+VALUE = 2', diff)
        self.assertIn('-VALUE = 1', diff)

    def test_unknown_check_is_rejected(self):
        with self.assertRaises(ValueError): self.task(check='shell-command')

    def test_path_traversal_and_sensitive_paths_rejected(self):
        for path in ['../escape.py', '/tmp/escape.py', '.git/config', '.GIT/config',
                     '.factory/factory.db', '.env', 'folder\\escape.py', 'a//b.py']:
            with self.subTest(path=path), self.assertRaises(ValueError): studio.safe_path(self.root, path)

    @unittest.skipIf(os.name == 'nt', 'Symlink privilege differs on Windows')
    def test_symlink_escape_rejected(self):
        (self.root / 'link').symlink_to(Path(self.temp.name))
        with self.assertRaises(ValueError): studio.safe_path(self.root, 'link/out.py')

    def test_command_timeout(self):
        with self.assertRaisesRegex(RuntimeError, 'timed out'):
            studio.run([sys.executable, '-c', 'import time; time.sleep(10)'], self.root, timeout=.15)

    def test_command_cancellation(self):
        event = threading.Event(); event.set()
        with self.assertRaisesRegex(RuntimeError, 'Cancelled'):
            studio.run([sys.executable, '-c', 'import time; time.sleep(10)'], self.root,
                       cancel=event)

    def test_http_authorization_and_invalid_requests(self):
        server = studio.ThreadingHTTPServer(('127.0.0.1', 0), studio.BaseHTTPRequestHandler)
        port = server.server_address[1]
        server.RequestHandlerClass = studio.handler(self.d, port, 'test-session')
        thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
        url = f'http://127.0.0.1:{port}'
        def request(path, data=None, **headers):
            req = Request(url + path, data=data, headers=headers)
            try:
                with urlopen(req, timeout=5) as r: return r.status, r.read()
            except HTTPError as e: return e.code, e.read()
        try:
            self.assertEqual(request('/')[0], 200)
            self.assertEqual(request('/api/state')[0], 403)
            self.assertEqual(request('/api/state', **{'X-Studio-Token': 'test-session'})[0], 200)
            self.assertEqual(request('/api/state', **{'X-Studio-Token': 'test-session', 'Origin': 'http://evil.invalid'})[0], 403)
            self.assertEqual(request('/', **{'Host': 'evil.invalid'})[0], 403)
            self.assertEqual(request('/api/note', b'{}', **{'Content-Type': 'application/json'})[0], 403)
            headers = {'X-Studio-Token': 'test-session', 'Content-Type': 'application/json'}
            self.assertEqual(request('/api/note', b'{bad', **headers)[0], 400)
            self.assertEqual(request('/unknown', **headers)[0], 404)
            self.assertEqual(request('/api/note', b'[]', **headers)[0], 400)
            self.assertEqual(request('/api/note', json.dumps({'note': '<img src=x onerror=alert(1)>'}).encode(), **headers)[0], 200)
            cache=self.d.state/'build-cache';cache.mkdir();(cache/'fixture').write_bytes(b'123')
            status,raw=request('/api/cleanup-preview',json.dumps({'groups':['build-cache']}).encode(),**headers)
            self.assertEqual(status,200);plan=json.loads(raw)
            status,raw=request('/api/cleanup-execute',json.dumps({'plan_id':plan['plan_id'],'external_writers_stopped':True}).encode(),**headers)
            self.assertEqual(status,200);self.assertEqual(json.loads(raw)['removed_apparent_bytes'],3)
            self.assertFalse(cache.exists())
        finally:
            server.shutdown(); server.server_close(); thread.join()

    # --- NEW V0.2 TESTS FOR THE 7 UPGRADES ---

    def test_35_accepted_worktree_auto_removed_preventing_5_task_deadlock(self):
        for i in range(2, 8):
            tid, t, reply = self.dispatch(content=f'VALUE = {i}\n')
            t = self.submit_wait(t, reply)
            self.d.accept(tid, t['rev'])
        self.assertEqual((self.root / 'app.py').read_text(), 'VALUE = 7\n')
        self.assertEqual(len(list((self.d.state / 'candidates').iterdir())), 0)

    def test_36_prune_candidates_removes_failed_worktrees_only(self):
        tid, t, reply = self.dispatch(content='VALUE = -1\n')
        t = self.submit_wait(t, reply)
        self.assertEqual(t['status'], 'FAILED')
        self.assertEqual(len(list((self.d.state / 'candidates').iterdir())), 1)
        plan = self.d.storage.preview(['candidates'])
        out = self.d.prune_candidates(plan['plan_id'], external_writers_stopped=True)
        self.assertEqual(out['removed_worktrees'], 1)
        self.assertEqual(len(list((self.d.state / 'candidates').iterdir())), 0)

    def test_37_fenced_json_and_structured_write_file_blocks_accepted(self):
        tid, t, reply = self.dispatch(content='VALUE = 42\n')
        fenced_json = "```json\n" + json.dumps(reply) + "\n```"
        t = self.submit_wait(t, fenced_json)
        self.assertEqual(t['status'], 'REVIEW')
        self.d.accept(tid, t['rev'])

        tid2, t2, reply2 = self.dispatch(content='VALUE = 99\n')
        sha = reply2['changes'][0]['expected_sha256']
        block_text = (
            f"TASK_ID: {tid2}\nREVISION: {t2['rev']}\nBASE_COMMIT: {t2['base']}\n"
            f"=== WRITE_FILE: app.py | EXPECTED_SHA256: {sha} ===\n"
            "```python\nVALUE = 99\n```\n=== END_WRITE_FILE ==="
        )
        t2 = self.submit_wait(t2, block_text)
        self.assertEqual(t2['status'], 'REVIEW')

    def test_38_rust_cargo_env_vars_preserved(self):
        with patch.dict(os.environ, {'CARGO_HOME': '/custom/cargo', 'RUSTUP_HOME': '/custom/rustup'}):
            env = studio.build_check_env(self.d.state)
        self.assertEqual(env.get('CARGO_HOME'), '/custom/cargo')
        self.assertEqual(env.get('RUSTUP_HOME'), '/custom/rustup')

    def test_39_module_scoped_history_saves_only_target_prefix(self):
        mod_dir = self.root / 'crates' / 'crm'
        mod_dir.mkdir(parents=True)
        (mod_dir / 'lib.rs').write_text('pub fn crm() {}\n')
        self.git('add', '.')
        self.git('-c', 'user.name=Test', '-c', 'user.email=test@invalid', 'commit', '-m', 'add crm')
        saved = self.d.save_history('CRM v1', scope_prefix='crates/crm')
        folder = Path(saved['path'])
        self.assertTrue((folder / 'files/crates/crm/lib.rs').is_file())
        self.assertFalse((folder / 'files/app.py').exists())

    def test_40_planner_prompt_from_inbox_note(self):
        prompt = self.d.planner_prompt('Add a VIP badge to CRM leads')
        self.assertIn('Add a VIP badge to CRM leads', prompt)
        self.assertIn('app.py', prompt)
        self.assertIn('"check":', prompt)

    def test_41_clean_storage_groups_when_idle(self):
        bc = self.d.state / 'build-cache' / 'dummy.rlib'
        bc.parent.mkdir(parents=True, exist_ok=True)
        bc.write_bytes(b'x' * 500)
        plan = self.d.storage.preview(['build-cache'])
        res = self.d.clean_storage_groups(['build-cache'], plan['plan_id'], external_writers_stopped=True)
        self.assertEqual(res['removed_apparent_bytes'], 500)
        self.assertFalse(bc.exists())

    def failed_candidate(self):
        tid, task, reply = self.dispatch(content='VALUE = -1\n')
        return tid, self.submit_wait(task, reply)

    def test_cleanup_requires_reviewed_plan(self):
        with self.assertRaises(studio.Conflict): self.d.prune_candidates()
        with self.assertRaises(studio.Conflict): self.d.clean_storage_groups(['build-cache'])

    def test_cleanup_preserves_unknown_candidate_folder(self):
        p=self.d.state/'candidates'/'unknown';p.mkdir(parents=True);(p/'notes.txt').write_text('valuable')
        plan=self.d.storage.preview(['candidates'])
        self.assertEqual(plan['items'],[])
        self.d.storage.execute(plan['plan_id'],True)
        self.assertTrue((p/'notes.txt').exists())

    def test_cleanup_preserves_blocked_and_review_candidates(self):
        tid, t=self.failed_candidate();p=Path(t['candidate'])
        with self.d.db() as c:c.execute("UPDATE tasks SET status='BLOCKED' WHERE id=?",(tid,))
        self.assertEqual(self.d.storage.preview(['candidates'])['items'],[])
        self.assertTrue(p.exists())

    def test_cleanup_honors_git_worktree_lock(self):
        tid,t=self.failed_candidate();p=Path(t['candidate'])
        self.d.git('worktree','lock',str(p))
        plan=self.d.storage.preview(['candidates'])
        self.assertEqual(plan['items'],[]);self.assertTrue(p.exists())

    def test_failed_candidate_manual_work_is_archived_before_cleanup(self):
        tid,t=self.failed_candidate();p=Path(t['candidate']);(p/'manual-notes.txt').write_text('keep these notes')
        plan=self.d.storage.preview(['candidates']);out=self.d.storage.execute(plan['plan_id'],True)
        self.assertFalse(p.exists());self.assertEqual(out['failed'],[])
        restored=Path(out['recovery_copies'][0])
        self.assertEqual((restored/'files/manual-notes.txt').read_text(),'keep these notes')
        self.assertEqual((restored/'files/app.py').read_text(),'VALUE = -1\n')
        self.assertGreater(out['preserved_copy_bytes'],0)

    def test_cleanup_rejects_stale_plan_before_removal(self):
        tid,t=self.failed_candidate();p=Path(t['candidate']);plan=self.d.storage.preview(['candidates'])
        (p/'app.py').write_text('new manual work')
        with self.assertRaises(ValueError):self.d.storage.execute(plan['plan_id'],True)
        self.assertTrue(p.exists())

    def test_cleanup_expiration_and_one_use(self):
        plan=self.d.storage.preview(['candidates'])
        self.d.storage.plans[plan['plan_id']]['expires_at']=0
        with self.assertRaises(ValueError):self.d.storage.execute(plan['plan_id'],True)
        plan=self.d.storage.preview(['candidates']);self.d.storage.execute(plan['plan_id'],True)
        with self.assertRaises(ValueError):self.d.storage.execute(plan['plan_id'],True)

    def test_cleanup_requires_external_writer_acknowledgement(self):
        tid,t=self.failed_candidate();plan=self.d.storage.preview(['candidates'])
        with self.assertRaises(ValueError):self.d.storage.execute(plan['plan_id'],False)
        self.assertTrue(Path(t['candidate']).exists())

    def test_cleanup_git_refusal_is_reported_and_original_preserved(self):
        tid,t=self.failed_candidate();p=Path(t['candidate']);plan=self.d.storage.preview(['candidates'])
        original=self.d.git
        def fail_remove(*args,**kwargs):
            if args[:2]==('worktree','remove'):raise RuntimeError('simulated Git refusal')
            return original(*args,**kwargs)
        self.d.git=fail_remove
        out=self.d.storage.execute(plan['plan_id'],True)
        self.assertTrue(p.exists());self.assertEqual(out['removed_worktrees'],0)
        self.assertIn('simulated',out['failed'][0]['error'])

    def test_cache_symlink_is_never_cleaned(self):
        if os.name=='nt':self.skipTest('Symlink privilege differs')
        outside=Path(self.temp.name)/'outside';outside.mkdir();(outside/'keep').write_text('safe')
        (self.d.state/'build-cache').symlink_to(outside,target_is_directory=True)
        with self.assertRaises(ValueError):self.d.storage.preview(['build-cache'])
        self.assertTrue((outside/'keep').exists())

    def test_candidate_root_symlink_is_rejected(self):
        if os.name=='nt':self.skipTest('Symlink privilege differs')
        outside=Path(self.temp.name)/'outside';outside.mkdir()
        (self.d.state/'candidates').symlink_to(outside,target_is_directory=True)
        tid,t,reply=self.dispatch()
        with self.assertRaises(ValueError):self.d.submit(tid,t['rev'],reply)

    def test_auto_cleanup_failure_keeps_successful_acceptance(self):
        tid,t,reply=self.dispatch();t=self.submit_wait(t,reply);p=Path(t['candidate'])
        self.d.git('worktree','lock',str(p))
        self.d.accept(tid,t['rev'])
        self.assertEqual(self.get(tid)['status'],'ACCEPTED')
        self.assertTrue(p.exists());self.assertIn('cleanup warning',self.get(tid)['log'])

    def test_partial_structured_response_rejected(self):
        tid,t,reply=self.dispatch();sha=reply['changes'][0]['expected_sha256']
        raw=(f"TASK_ID: {tid}\nREVISION: {t['rev']}\nBASE_COMMIT: {t['base']}\n"
             f"=== WRITE_FILE: app.py | EXPECTED_SHA256: {sha} ===\n```python\nVALUE = 2\n```\n=== END_WRITE_FILE ===\n"
             "=== WRITE_FILE: more.py | EXPECTED_SHA256: null ===\n```python\ntruncated")
        with self.assertRaises(ValueError):studio.parse_reply_payload(raw)
        self.assertEqual((self.root/'app.py').read_text(),'VALUE = 1\n')

    def test_structured_response_preserves_final_newline(self):
        raw='TASK_ID: T-example\nREVISION: 2\nBASE_COMMIT: base\n=== WRITE_FILE: a.py | EXPECTED_SHA256: null ===\n```python\nx=1\n```\n=== END_WRITE_FILE ==='
        self.assertEqual(studio.parse_reply_payload(raw)['changes'][0]['content'],'x=1\n')

    def test_duplicate_structured_metadata_is_rejected(self):
        raw='TASK_ID: T-a\nTASK_ID: T-b\nREVISION: 2\nBASE_COMMIT: base\n'
        with self.assertRaises(ValueError):studio.parse_reply_payload(raw)

    def test_json_duplicate_keys_are_rejected(self):
        with self.assertRaises(ValueError):studio.parse_reply_payload('{"task_id":"a","task_id":"b"}')

    def test_fenced_task_json_is_importable(self):
        import protocol
        spec=dict(title='Test',goal='VALUE becomes 2',read=['app.py'],write=['app.py'],check='python-tests')
        tid=self.d.new_task(protocol.json_object('```json\n'+json.dumps(spec)+'\n```'))
        self.assertEqual(self.get(tid)['status'],'QUEUED')

    def test_committed_history_does_not_copy_same_size_live_mutation(self):
        original=self.d.git
        def mutate(*args,**kwargs):
            result=original(*args,**kwargs)
            if args and args[0]=='ls-tree':(self.root/'app.py').write_text('VALUE = 9\n')
            return result
        self.d.git=mutate;saved=self.d.save_history()
        self.assertEqual((Path(saved['path'])/'files/app.py').read_text(),'VALUE = 1\n')

    def test_module_export_does_not_replace_whole_project_latest(self):
        folder=self.root/'crates/crm';folder.mkdir(parents=True);(folder/'lib.rs').write_text('pub fn crm() {}\n')
        self.git('add','.');self.git('-c','user.name=Test','-c','user.email=test@invalid','commit','-m','module')
        whole=self.d.save_history();module=self.d.save_history(scope_prefix='crates/crm')
        latest=(self.d.history_dir/'LATEST.txt').read_text()
        self.assertIn(whole['path'],latest);self.assertNotIn(module['path'],latest)
        pointers=json.loads((self.d.history_dir/'LATEST-MODULES.json').read_text())
        self.assertEqual(pointers['crates/crm/']['version'],module['id'])

    def test_scope_prefix_rejects_absolute_and_ambiguous_values(self):
        for value in ['/crates/crm','crates//crm','crates/crm/','.',False,None,[]]:
            with self.subTest(value=value),self.assertRaises(ValueError):studio.safe_prefix(value)

    def test_task_module_scope_covers_write_scope(self):
        with self.assertRaises(ValueError):self.task(module_scope='crates/crm')

    def test_zero_discovered_tests_cannot_pass_check(self):
        (self.root/'tests/test_app.py').write_text('import unittest\n')
        self.git('add','.');self.git('-c','user.name=Test','-c','user.email=test@invalid','commit','-m','zero tests')
        tid,t,reply=self.dispatch();t=self.submit_wait(t,reply)
        self.assertEqual(t['status'],'FAILED');self.assertIn('Ran 0 tests',t['log'])

    def test_check_cannot_restage_a_different_candidate(self):
        (self.root/'tests/test_app.py').write_text(
            'import unittest,subprocess\nfrom pathlib import Path\n'
            'class Changes(unittest.TestCase):\n def test_mutates(self):\n'
            '  Path("app.py").write_text("VALUE = 999\\n")\n'
            '  subprocess.run(["git","add","app.py"],check=True)\n')
        self.git('add','.');self.git('-c','user.name=Test','-c','user.email=test@invalid','commit','-m','staged mutation fixture')
        tid,t,reply=self.dispatch();t=self.submit_wait(t,reply)
        self.assertEqual(t['status'],'FAILED');self.assertIn('staged candidate',t['log'])

    def test_planner_example_uses_a_real_check_identifier(self):
        text=self.d.planner_prompt('Improve app')
        self.assertIn('"check": "python-tests"',text)
        self.assertNotIn('cargo-tests (or',text)

    def test_packet_has_one_clear_instruction_to_json_boundary(self):
        tid=self.task();text=self.d.packet(tid,self.get(tid)['rev'])
        payload=json.loads(text.split('\n\n',1)[1])
        self.assertEqual(payload['task_id'],tid)

    def test_additive_upgrade_preserves_legacy_task_and_registers_candidate(self):
        tid,t=self.failed_candidate();candidate=t['candidate'];self.d.close()
        import sqlite3
        with contextlib.closing(sqlite3.connect(self.root/'.factory/factory.db')) as c:c.execute('DROP TABLE candidates')  # F-09: `with conn` does not close it
        self.d=studio.Desk(self.root,reserve_bytes=0)
        self.assertEqual(self.get(tid)['status'],'FAILED')
        plan=self.d.storage.preview(['candidates'])
        self.assertTrue(any(x['path']==candidate for x in plan['items']))
        self.assertEqual((self.root/'app.py').read_text(),'VALUE = 1\n')


class PathHardeningTests(unittest.TestCase):
    def test_windows_aliases_and_git_config_rejected(self):
        root = Path(tempfile.mkdtemp())
        for bad in (".git.", "src/.git.", ".gitmodules", "a/.gitattributes", "con", "src/NUL.txt",
                    "aux.py", "COM1", "lpt9.log", "dir./x", "x."):
            with self.assertRaises(ValueError, msg=bad):
                studio.safe_path(root, bad)
        with self.assertRaises(ValueError):
            studio.safe_prefix("src/lib.")
        for ok in (".gitignore", "src/console.py", "src/connect.rs", "docs/README.md", "a/b-c_d.txt"):
            studio.safe_path(root, ok)


if __name__ == '__main__':
    unittest.main()
