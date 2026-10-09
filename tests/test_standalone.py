import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import urllib.error
from unittest.mock import patch
import unittest
import test_followup as core
f, SESSION = core.f, core.SESSION


class StandaloneTests(unittest.TestCase):
    setUp = core.FollowupTests.setUp
    tearDown = core.FollowupTests.tearDown
    register = core.FollowupTests.register
    msg = core.FollowupTests.msg
    events = core.FollowupTests.events
    def test_missing_config_fails_before_registration(self):
        with patch.object(f, 'TEAM', ''):
            with self.assertRaisesRegex(ValueError, 'SLACK_TEAM_ID'):
                self.register()
        self.assertEqual(self.db.execute('SELECT count(*) FROM watches').fetchone()[0], 0)

    def test_profile_change_refuses_existing_watch(self):
        w = self.register()
        with patch.object(f, 'OWNER', 'UANOTHER'):
            with self.assertRaisesRegex(ValueError, 'identity_changed'):
                f.load(self.db, w['id'])

    def test_auth_identity_rejects_other_team_and_bot_user(self):
        for result in [{'team_id': 'TOTHER', 'user_id': f.OWNER},
                       {'team_id': f.TEAM, 'user_id': f.OWNER, 'bot_id': 'BTEST'}]:
            with patch.object(f.slack, 'default_user_token', return_value='fixture'), \
                 patch.object(f.slack, 'api_call', return_value=result):
                with self.assertRaises(RuntimeError):
                    f.api_identity()

    def test_pagination_progress_saved_and_not_lost_on_rate_limit(self):
        w = self.register()
        first = {'messages': [self.msg()], 'response_metadata': {'next_cursor': 'page2'}, 'has_more': True}
        with patch.object(f.slack, 'api_call', return_value=first) as api, patch.object(f, 'deliver'):
            f.tick(self.db, w['id'], self.path, now=1060, token='fixture')
            self.assertEqual(api.call_args.kwargs['params']['limit'], 15)
        self.assertEqual(f.load(self.db, w['id'])['scan_cursors'], {'thread': 'page2'})
        with patch.object(f.slack, 'api_call', side_effect=f.slack.RateLimited(600)), patch.object(f, 'deliver'):
            f.tick(self.db, w['id'], self.path, now=1180, token='fixture')
        self.assertEqual(len(self.events(w)), 1)
        self.assertEqual(f.load(self.db, w['id'])['scan_cursors'], {'thread': 'page2'})
        with patch.object(f.slack, 'api_call', return_value={'messages': [self.msg('1700.000001')]}) as api, patch.object(f, 'deliver'):
            f.tick(self.db, w['id'], self.path, now=1780, token='fixture')
            self.assertEqual(api.call_args.kwargs['params']['cursor'], 'page2')
        self.assertEqual(len(self.events(w)), 2)
        self.assertEqual(f.load(self.db, w['id'])['scan_cursors'], {})

    def test_rate_limit_blocks_other_watches_without_losing_events(self):
        w = self.register()
        other = self.register(channel='DOTHER')
        with patch.object(f.slack, 'api_call', side_effect=f.slack.RateLimited(600)), patch.object(f, 'deliver'):
            f.tick(self.db, w['id'], self.path, now=1060, token='fixture')
        with patch.object(f.slack, 'api_call') as api, patch.object(f, 'deliver'):
            f.tick(self.db, other['id'], self.path, now=1100, token='fixture')
            api.assert_not_called()

    def test_dm_scan_ignores_unrelated_thread(self):
        w = self.register(thread=None)
        with patch.object(f.slack, 'api_call', return_value={'messages': [self.msg(), self.msg('1100.000001', thread_ts='999.000001')]}):
            result = f.fetch(w, 'fixture')
        self.assertEqual([m['ts'] for _, m in result], ['1010.000001'])

    def test_default_does_not_start_recovery_worker(self):
        w = self.register(owner_pid=123, owner_birth='old')
        f.ingest(self.db, w['id'], [('D0123', self.msg())], 1100)
        with patch.object(f, 'pid_birth', return_value=None), patch.object(f, 'recover') as rec, patch.object(f, 'deliver'):
            f.tick(self.db, w['id'], self.path, now=1100)
        rec.assert_not_called()

    def test_transport_429_and_error_redaction(self):
        error = urllib.error.HTTPError('https://slack.com/api/auth.test', 429, 'fixture', {'Retry-After': '90'}, None)
        with patch.object(f.slack.OPENER, 'open', side_effect=error):
            with self.assertRaises(f.slack.RateLimited) as got:
                f.slack.api_call('auth.test', 'credential-fixture')
        self.assertEqual(got.exception.retry_after, 90)
        with patch.object(f.slack.OPENER, 'open', side_effect=OSError('credential-fixture')):
            with self.assertRaises(f.slack.SlackError) as got:
                f.slack.api_call('auth.test', 'credential-fixture')
        self.assertNotIn('credential-fixture', str(got.exception))

    def test_transport_token_file_permissions_and_no_redirect(self):
        p = Path(self.tmp.name) / 'token'
        p.write_text('fixture-only')
        p.chmod(0o644)
        with patch.dict(os.environ, {'SLACK_USER_TOKEN_FILE': str(p)}, clear=True):
            with self.assertRaises(ValueError):
                f.slack.default_user_token()
            p.chmod(0o600)
            self.assertEqual(f.slack.default_user_token(), 'fixture-only')
        self.assertIsNone(f.slack.NoRedirect().redirect_request(None, None, 302, None, None, 'https://example.invalid'))

    def test_cli_escalation_defaults_to_no_network_dry_run(self):
        w = self.register()
        f.ingest(self.db, w['id'], [('D0123', self.msg())], 1100)
        q = Path(self.tmp.name) / 'question.txt';q.write_text('Which option?')
        h = Path(self.tmp.name) / 'holding.txt';h.write_text('Checking the decision.')
        script = Path(f.__file__)
        env = {**os.environ, 'CODEX_THREAD_ID': SESSION, 'SLACK_TEAM_ID': f.TEAM,
               'SLACK_OWNER_ID': f.OWNER, 'SLACK_BOT_USER_ID': f.BOT, 'SLACK_ESCALATION_CHANNEL': f.ESCALATION_CHANNEL}
        out = subprocess.run([sys.executable, str(script), '--db', str(self.path), 'escalate',
                              '--event', self.events(w)[0]['id'], '--question-file', str(q),
                              '--holding-message-file', str(h)], env=env, capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertTrue(json.loads(out.stdout)['dry_run'])
        self.assertEqual(self.db.execute('SELECT count(*) FROM escalations').fetchone()[0], 0)

    def test_reregister_cannot_bypass_identity_binding(self):
        self.register()
        with patch.object(f, 'TEAM', 'TANOTHER'):
            with self.assertRaisesRegex(ValueError, 'identity_changed'):
                self.register()

    def test_rearm_discards_old_pagination_cursor(self):
        w = self.register()
        with f.transaction(self.db):
            w.update(state='expired', scan_cursors={'thread': 'old-page'}, scan_stream=1)
            f.save(self.db, w)
        w = f.rearm(self.db, w['id'], 'waiting', '6000.000001', now=6000)
        self.assertEqual(w['scan_cursors'], {})
        self.assertEqual(w['scan_stream'], 0)

    def test_non_timestamp_since_rejected(self):
        for value in ['nan', 'inf', 'text', None]:
            with self.assertRaises(ValueError):
                self.register(since=value)

    def test_read_event_exact_reference_marks_changed_content_without_storage(self):
        w = self.register()
        f.ingest(self.db, w['id'], [('D0123', self.msg())], 1100)
        e = self.events(w)[0]
        with patch.object(f, 'api_identity', return_value='fixture'), patch.object(f.slack, 'api_call', return_value={'messages': [self.msg(text='Updated synthetic reply')]}) as api:
            result = f.read_event(self.db, e['id'])
        self.assertTrue(result['changed_since_observed'])
        self.assertEqual(result['message']['text'], 'Updated synthetic reply')
        self.assertEqual(api.call_args.args[0], 'conversations.replies')
        self.assertEqual(api.call_args.kwargs['params']['oldest'], e['ts'])
        self.assertEqual(self.events(w)[0]['digest'], e['digest'])
        self.assertNotIn('Updated synthetic reply', self.path.read_bytes().decode(errors='ignore'))

    def test_read_event_refuses_stale_session_before_network(self):
        w = self.register()
        f.ingest(self.db, w['id'], [('D0123', self.msg())], 1100)
        with patch.dict(f.os.environ, {'CODEX_THREAD_ID': 'different'}), patch.object(f, 'api_identity') as auth:
            with self.assertRaisesRegex(ValueError, 'current_session_must_match'):
                f.read_event(self.db, self.events(w)[0]['id'])
            auth.assert_not_called()
