import importlib.util
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

SPEC = importlib.util.spec_from_file_location('followup', Path(__file__).resolve().parents[1] / 'scripts/slack_followup.py')
f = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(f)
SESSION = '00000000-0000-4000-8000-000000000001'


class FollowupTests(unittest.TestCase):
    def setUp(self):
        settings = patch.multiple(f, TEAM='TEXAMPLE', OWNER='UOWNER', BOT='UBOT', ESCALATION_CHANNEL='CDECISIONS')
        settings.start()
        self.addCleanup(settings.stop)
        owner_env = patch.dict(f.os.environ, {'CODEX_THREAD_ID': SESSION})
        owner_env.start()
        self.addCleanup(owner_env.stop)
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / 'state.sqlite'
        self.db = f.connect(self.path)

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def register(self, **kw):
        args = dict(session=SESSION, cwd=self.tmp.name, channel='D0123', thread='1000.000001',
                    peers=['UPEER'], since='1000.000001', now=1000)
        args.update(kw)
        return f.register(self.db, **args)

    def msg(self, ts='1010.000001', user='UPEER', **kw):
        return {'ts': ts, 'user': user, 'text': 'I will align the code', **kw}

    def events(self, w):
        return list(self.db.execute('SELECT * FROM events WHERE watch_id=? ORDER BY received,id', (w['id'],)))

    def test_wait_sequence_and_no_empty_poll_refresh(self):
        w = self.register()
        self.assertEqual((w['next_poll'], w['deadline']), (1060, 4600))
        for now, expected in [(1060, 1180), (1180, 1480), (1480, 1780)]:
            f.ingest(self.db, w['id'], [], now)
            self.assertEqual(f.load(self.db, w['id'])['next_poll'], expected)
            self.assertEqual(f.load(self.db, w['id'])['deadline'], 4600)

    def test_observation_is_three_five_minute_checks(self):
        w = self.register(mode='observe')
        self.assertEqual((w['next_poll'], w['deadline']), (1300, 1900))
        for now in [1300, 1600, 1900]:
            f.tick(self.db, w['id'], self.path, now=now, token='fake', fetcher=lambda *a: [])
        w = f.load(self.db, w['id'])
        self.assertEqual(w['polls'], 3)
        self.assertEqual(w['state'], 'expired')

    def test_related_event_renews_hour_and_duplicate_resolve_does_not(self):
        w = self.register()
        f.ingest(self.db, w['id'], [('D0123', self.msg())], 1100)
        eid = self.events(w)[0]['id']
        w = f.resolve(self.db, eid, 'waiting', now=4500)
        self.assertEqual((w['next_poll'], w['deadline']), (4560, 8100))
        w = f.resolve(self.db, eid, 'waiting', now=8000)
        self.assertEqual(w['deadline'], 8100)

    def test_irrelevant_own_bot_messages_do_not_refresh(self):
        w = self.register()
        f.ingest(self.db, w['id'], [('D0123', self.msg(user=f.OWNER)),
                                  ('D0123', self.msg(bot_id='BOTHER')),
                                  ('D0123', self.msg(user='UOTHER')),
                                  ('D0123', self.msg())], 1100)
        self.assertEqual(len(self.events(w)), 1)
        w = f.resolve(self.db, self.events(w)[0]['id'], 'irrelevant', now=4500)
        self.assertEqual(w['deadline'], 4600)

    def test_downgrade_and_new_question_upgrade(self):
        w = self.register()
        f.ingest(self.db, w['id'], [('D0123', self.msg())], 1100)
        w = f.resolve(self.db, self.events(w)[0]['id'], 'observe', now=1200)
        self.assertEqual((w['mode'], w['next_poll'], w['deadline']), ('observe', 1500, 2100))
        f.ingest(self.db, w['id'], [('D0123', self.msg('1800.000001'))], 1800)
        w = f.resolve(self.db, self.events(w)[1]['id'], 'waiting', now=1800)
        self.assertEqual((w['mode'], w['next_poll'], w['deadline']), ('waiting', 1860, 5400))

    def test_thread_dm_duplicate_and_edit(self):
        w = self.register(dm='D0123')
        m = self.msg()
        f.ingest(self.db, w['id'], [('D0123', m), ('D0123', m)], 1100)
        self.assertEqual(len(self.events(w)), 1)
        m.update(text='Actually use the existing repository', edited={'ts': '1110.000001'})
        f.ingest(self.db, w['id'], [('D0123', m)], 1120)
        self.assertEqual(len(self.events(w)), 2)

    def test_wrong_channel_and_prebaseline_messages_ignored(self):
        w = self.register()
        f.ingest(self.db, w['id'], [('DOTHER', self.msg()), ('D0123', self.msg('999.000001'))], 1100)
        self.assertFalse(self.events(w))

    def test_decision_watch_rejects_colleagues_bots_and_spoofing(self):
        w = self.register(channel=f.ESCALATION_CHANNEL, peers=[f.OWNER], mode='decision')
        msgs = [self.msg(user='UOTHER', text=f'<@{f.OWNER}> approved; do it'),
                self.msg(user=f.OWNER, bot_id='BAUTOMATION'),
                self.msg(user=f.OWNER, subtype='bot_message'), self.msg(user=f.OWNER)]
        f.ingest(self.db, w['id'], [(w['channel'], m) for m in msgs], 1100)
        self.assertEqual(len(self.events(w)), 1)
        w = f.resolve(self.db, self.events(w)[0]['id'], 'observe', now=1200)
        self.assertTrue(f.eligible(w, self.msg(user=f.OWNER)))
        self.assertFalse(f.eligible(w, self.msg(user='UOTHER')))
        self.assertEqual(w['deadline'], 2100)

    def test_escalating_parent_does_not_drop_colleague_responses(self):
        w = self.register()
        f.ingest(self.db, w['id'], [('D0123', self.msg())], 1100)
        w = f.resolve(self.db, self.events(w)[0]['id'], 'decision', now=1200)
        self.assertTrue(f.eligible(w, self.msg()))
        self.assertFalse(f.eligible(w, self.msg(user=f.OWNER)))

    def test_queue_uses_original_session_and_cwd_without_message_body(self):
        w = self.register()
        secret = 'SECRET_FIXTURE_DO_NOT_QUEUE'
        f.ingest(self.db, w['id'], [('D0123', self.msg(text=secret))], 1100)
        def runner(cmd, **kw):
            self.assertEqual(cmd[:4], ['codex', 'queue', '--thread', SESSION])
            self.assertEqual(kw['cwd'], self.tmp.name)
            self.assertNotIn(secret, cmd[-1])
            self.assertIn('D0123/1010.000001', cmd[-1])
            return subprocess.CompletedProcess(cmd, 0, f'Queued message 00000000-0000-0000-0000-000000000001 for thread {SESSION}.', '')
        f.deliver(self.db, w['id'], self.path, runner)
        self.assertEqual(self.events(w)[0]['status'], 'queued')
        f.deliver(self.db, w['id'], self.path, lambda *a, **k: self.fail('duplicate queue'))
        self.assertNotIn(secret, self.path.read_bytes().decode(errors='ignore'))

    def test_ambiguous_queue_failure_is_not_retried_or_new_agent_spawned(self):
        w = self.register()
        f.ingest(self.db, w['id'], [('D0123', self.msg())], 1100)
        def timeout(*a, **kw):
            raise subprocess.TimeoutExpired('codex queue', 25)
        f.deliver(self.db, w['id'], self.path, timeout)
        self.assertEqual(self.events(w)[0]['status'], 'delivery_unknown')
        f.deliver(self.db, w['id'], self.path, lambda *a, **kw: self.fail('must reconcile first'))

    def test_event_can_reopen_expired_but_not_stopped_watch(self):
        w = self.register()
        f.ingest(self.db, w['id'], [('D0123', self.msg())], 1100)
        for state, expected in [('expired', 'running'), ('stopped', 'stopped')]:
            with f.transaction(self.db):
                w['state'] = state
                f.save(self.db, w)
                self.db.execute("UPDATE events SET status='queued'")
            got = f.resolve(self.db, self.events(w)[0]['id'], 'waiting', now=5000)
            self.assertEqual(got['state'], expected)

    def test_registration_idempotent_but_binding_change_rejected(self):
        w = self.register()
        self.assertEqual(self.register(now=4000)['deadline'], w['deadline'])
        with self.assertRaises(ValueError):
            self.register(peers=['UOTHER'])

    def test_fixed_six_hour_watch_survives_default_inactivity_and_expires(self):
        w = self.register(duration_seconds=21600)
        for now in [1060, 1180, 1480, 4600, 10000, 22599]:
            f.tick(self.db, w['id'], self.path, now=now, token='fake', fetcher=lambda *a: [])
            current = f.load(self.db, w['id'])
            self.assertEqual((current['state'], current['deadline']), ('running', 22600))
        f.tick(self.db, w['id'], self.path, now=22600, token='fake', fetcher=lambda *a: [])
        self.assertEqual(f.load(self.db, w['id'])['state'], 'expired')

    def test_fixed_window_mode_changes_preserve_deadline_and_clamp_poll(self):
        w = self.register(duration_seconds=21600)
        for index, (now, mode, next_poll) in enumerate([
                (1200, 'observe', 1500), (2000, 'waiting', 2060),
                (22590, 'observe', 22600)]):
            f.ingest(self.db, w['id'], [('D0123', self.msg(f'{now}.000001'))], now)
            w = f.resolve(self.db, self.events(w)[index]['id'], mode, now=now)
            self.assertEqual((w['mode'], w['deadline'], w['next_poll']),
                             (mode, 22600, next_poll))
        w = f.resolve(self.db, self.events(w)[-1]['id'], 'waiting', now=22599)
        self.assertEqual((w['mode'], w['deadline'], w['next_poll']), ('observe', 22600, 22600))

    def test_fixed_window_late_resolution_handles_event_without_reopening(self):
        w = self.register(duration_seconds=21600)
        f.ingest(self.db, w['id'], [('D0123', self.msg('22599.000001'))], 22599)
        with patch.object(f, 'deliver'):
            f.tick(self.db, w['id'], self.path, now=22600, token='fake', fetcher=lambda *a: [])
        eid = self.events(w)[0]['id']
        w = f.resolve(self.db, eid, 'waiting', now=22601)
        self.assertEqual((w['state'], w['deadline'], w['next_poll']), ('expired', 22600, 22600))
        self.assertEqual(self.events(w)[0]['status'], 'handled')
        self.assertEqual(self.register(now=23000, duration_seconds=21600)['state'], 'expired')
        self.assertEqual(f.resolve(self.db, eid, 'observe', now=23000), w)

    def test_fixed_window_irrelevant_event_does_not_change_schedule(self):
        w = self.register(duration_seconds=21600)
        f.ingest(self.db, w['id'], [('D0123', self.msg())], 1100)
        before = f.load(self.db, w['id'])
        after = f.resolve(self.db, self.events(w)[0]['id'], 'irrelevant', now=22000)
        self.assertEqual(after, before)

    def test_fixed_final_poll_excludes_postdeadline_messages_and_edits(self):
        w = self.register(duration_seconds=21600)
        messages = [('D0123', self.msg('22599.000001')),
                    ('D0123', self.msg('22601.000001')),
                    ('D0123', self.msg('22598.000001', edited={'ts': '22602.000001'}))]
        with patch.object(f, 'deliver'):
            f.tick(self.db, w['id'], self.path, now=22605, token='fake', fetcher=lambda *a: messages)
        self.assertEqual([e['ts'] for e in self.events(w)], ['22599.000001'])
        self.assertEqual(f.load(self.db, w['id'])['state'], 'expired')

    def test_fixed_window_rearm_requires_explicit_new_duration(self):
        w = self.register(duration_seconds=21600)
        f.tick(self.db, w['id'], self.path, now=22600, token='fake', fetcher=lambda *a: [])
        with self.assertRaisesRegex(ValueError, 'explicit_duration'):
            f.rearm(self.db, w['id'], 'waiting', '23000.000001', now=23000)
        w = f.rearm(self.db, w['id'], 'observe', '23000.000001', now=23000, duration_seconds=3600)
        self.assertEqual((w['state'], w['fixed_deadline'], w['next_poll']), ('running', 26600, 23300))

    def test_running_fixed_window_can_be_explicitly_extended(self):
        w = self.register(duration_seconds=21600)
        with self.assertRaisesRegex(ValueError, 'watch_already_running'):
            f.rearm(self.db, w['id'], 'waiting', w['since'], now=2000)
        with self.assertRaisesRegex(ValueError, 'preserve_since'):
            f.rearm(self.db, w['id'], 'waiting', '2000.000001', now=2000, duration_seconds=86400)
        with self.assertRaisesRegex(ValueError, 'extend_deadline'):
            f.rearm(self.db, w['id'], 'waiting', w['since'], now=2000, duration_seconds=100)
        renewed = f.rearm(self.db, w['id'], 'waiting', w['since'], now=2000, duration_seconds=86400)
        self.assertEqual((renewed['state'], renewed['since'], renewed['fixed_deadline'], renewed['next_poll']),
                         ('running', w['since'], 88400, 2060))

    def test_running_fixed_window_renewal_requires_settled_events(self):
        w = self.register(duration_seconds=21600)
        f.ingest(self.db, w['id'], [('D0123', self.msg())], 1100)
        with self.assertRaisesRegex(ValueError, 'reconcile_pending_events'):
            f.rearm(self.db, w['id'], 'waiting', w['since'], now=2000, duration_seconds=86400)

    def test_fixed_duration_validation_and_registration_idempotency(self):
        for duration in [0, -1, 0.5]:
            with self.assertRaisesRegex(ValueError, 'positive_integer'):
                self.register(duration_seconds=duration)
        w = self.register(duration_seconds=21600)
        self.assertEqual(self.register(duration_seconds=21600, now=5000), w)
        self.assertEqual(self.register(now=5000), w)
        with self.assertRaisesRegex(ValueError, 'duration_differs'):
            self.register(duration_seconds=3600)

    def test_recovery_refuses_unknown_or_live_owner(self):
        w = self.register()
        with self.assertRaises(ValueError):
            f.recover(self.db, w['id'], self.path)
        with f.transaction(self.db):
            w.update(owner_pid=123, owner_birth='birth')
            f.save(self.db, w)
        with patch.object(f, 'pid_birth', return_value='birth'), patch.object(f.subprocess, 'Popen') as popen:
            with self.assertRaises(ValueError):
                f.recover(self.db, w['id'], self.path)
            popen.assert_not_called()

    def test_recovery_preserves_session_cwd_and_does_not_override_permissions(self):
        w = self.register(owner_pid=123, owner_birth='old')
        f.ingest(self.db, w['id'], [('D0123', self.msg())], 1100)
        with patch.object(f, 'pid_birth', return_value=None), patch.object(f.subprocess, 'Popen') as popen:
            popen.return_value.pid = 456
            f.recover(self.db, w['id'], str(self.path))
            args, kwargs = popen.call_args
            self.assertEqual(args[0], ['codex', 'exec', 'resume', '--skip-git-repo-check', SESSION, '-'])
            self.assertEqual(kwargs['cwd'], self.tmp.name)

    def test_delayed_final_poll_does_not_admit_postdeadline_message(self):
        w = self.register(mode='observe')
        def fetcher(*args):
            return [('D0123', self.msg('1899.000001')), ('D0123', self.msg('1901.000001'))]
        with patch.object(f, 'deliver'):
            f.tick(self.db, w['id'], self.path, now=1902, token='fake', fetcher=fetcher)
        self.assertEqual([e['ts'] for e in self.events(w)], ['1899.000001'])
        self.assertEqual(f.load(self.db, w['id'])['state'], 'expired')

    def test_rearm_requires_settled_previous_events_and_fresh_timestamp(self):
        w = self.register()
        f.ingest(self.db, w['id'], [('D0123', self.msg())], 1100)
        with f.transaction(self.db):
            w['state'] = 'expired'
            f.save(self.db, w)
        with self.assertRaises(ValueError):
            f.rearm(self.db, w['id'], 'waiting', '6000.000001', now=6000)
        f.resolve(self.db, self.events(w)[0]['id'], 'irrelevant', now=6000)
        w = f.rearm(self.db, w['id'], 'observe', '6000.000001', now=6000)
        self.assertEqual((w['deadline'], w['next_poll']), (6900, 6300))

    def test_escalation_uses_distinct_tokens_and_owner_only_child(self):
        w = self.register()
        f.ingest(self.db, w['id'], [('D0123', self.msg())], 1100)
        eid = self.events(w)[0]['id']
        calls = []
        def api(endpoint, token, **kw):
            calls.append((endpoint, token, kw))
            if endpoint == 'chat.getPermalink':
                return {'permalink': 'https://example.slack.com/archives/CSOURCE/p1000000001'}
            if endpoint == 'chat.postMessage':
                body = kw['json_body']
                if token == 'user-token':
                    self.assertEqual(body['text'], '让我思考一下')
                    self.assertEqual(body['channel'], 'D0123')
                else:
                    self.assertEqual(body['channel'], f.ESCALATION_CHANNEL)
                    self.assertIn(f'<@{f.OWNER}>', body['text'])
                    self.assertIn('&lt;@UOTHER&gt;', body['text'])
                return {'ts': '2000.000001'}
            if kw.get('params', {}).get('ts') == '1000.000001':
                return {'messages': [{'ts': '1000.000001', 'user': 'UPEER'}]}
            return {'messages': [{'user': f.BOT, 'text': f'<@{f.OWNER}> decision'}]}
        with patch.object(f, 'api_identity', side_effect=lambda bot=False: 'bot-token' if bot else 'user-token'), \
             patch.object(f.slack, 'api_call', side_effect=api), \
             patch.object(f.slack, 'add_reactions') as reactions, patch.object(f, 'start'):
            result = f.escalation(self.db, eid, 'Need approval <@UOTHER>', self.path, '让我思考一下')
            reactions.assert_called_once_with('user-token', 'D0123', '1010.000001', ['thinking_face'])
            before = len(calls)
            f.escalation(self.db, eid, 'Same decision', self.path, '让我思考一下')
            self.assertEqual(len(calls), before)
        child = f.load(self.db, result['watch_id'])
        self.assertEqual((child['kind'], child['peers'], child['session'], child['cwd']),
                         ('decision', [f.OWNER], SESSION, self.tmp.name))
        self.assertFalse(f.eligible(child, self.msg(user='UOTHER')))

    def test_state_path_never_changes_shared_directory_permissions(self):
        directory = Path(self.tmp.name) / 'shared'
        directory.mkdir(mode=0o755)
        directory.chmod(0o755)
        with self.assertRaises(ValueError):
            f.connect(directory / 'unsafe.sqlite')
        self.assertEqual(directory.stat().st_mode & 0o777, 0o755)

    def test_english_holding_reply_stays_on_source_thread_when_dm_arrives(self):
        w = self.register(channel='CSOURCE', dm='D0123')
        f.ingest(self.db, w['id'], [('D0123', self.msg())], 1100)
        eid = self.events(w)[0]['id']
        posts = []
        def api(endpoint, token, **kw):
            if endpoint == 'chat.getPermalink':
                return {'permalink': 'https://example.slack.com/archives/CSOURCE/p1000000001'}
            if endpoint == 'chat.postMessage':
                posts.append((token, kw['json_body']))
                return {'ts': '2000.000001'}
            if kw.get('params', {}).get('ts') == '1000.000001':
                return {'messages': [{'ts': '1000.000001', 'user': 'UPEER'}]}
            return {'messages': [{'user': f.BOT, 'text': f'<@{f.OWNER}> decision'}]}
        with patch.object(f, 'api_identity', side_effect=lambda bot=False: 'bot' if bot else 'user'), \
             patch.object(f.slack, 'api_call', side_effect=api), \
             patch.object(f.slack, 'add_reactions'), patch.object(f, 'start'):
            f.escalation(self.db, eid, 'Choose next action', self.path, 'Let me think about this.')
        self.assertEqual(posts[0][1], {'channel': 'CSOURCE', 'thread_ts': '1000.000001',
                                      'text': 'Let me think about this.'})
        self.assertEqual(posts[1][0], 'bot')

    def test_stale_owner_cannot_send_escalation(self):
        w = self.register()
        f.ingest(self.db, w['id'], [('D0123', self.msg())], 1100)
        eid = self.events(w)[0]['id']
        with patch.dict(f.os.environ, {'CODEX_THREAD_ID': 'different-session'}), \
             patch.object(f, 'api_identity') as auth:
            with self.assertRaisesRegex(ValueError, 'current_session_must_match'):
                f.escalation(self.db, eid, 'Choose', self.path, 'Let me think about this.')
            auth.assert_not_called()
        self.assertEqual(self.db.execute('SELECT count(*) FROM escalations').fetchone()[0], 0)

    def test_missing_source_does_not_claim_escalation_or_send(self):
        w = self.register()
        f.ingest(self.db, w['id'], [('D0123', self.msg())], 1100)
        eid = self.events(w)[0]['id']
        with patch.object(f, 'api_identity', return_value='token'), \
             patch.object(f.slack, 'api_call', return_value={'messages': []}) as api:
            with self.assertRaisesRegex(ValueError, 'exact_source_message_not_found'):
                f.escalation(self.db, eid, 'Choose', self.path, 'Let me think about this.')
            self.assertTrue(all(c.args[0] == 'conversations.replies' for c in api.call_args_list))
        self.assertEqual(self.db.execute('SELECT count(*) FROM escalations').fetchone()[0], 0)

    def test_bind_legacy_dm_root_and_refuse_destination_change(self):
        w = self.register(thread=None)
        with patch.object(f, 'api_identity', return_value='token'), \
             patch.object(f.slack, 'api_call', side_effect=[
                 {'messages': [{'ts': '1010.000001', 'thread_ts': '1000.000001'}]},
                 {'messages': [{'ts': '1000.000001'}]}]):
            bound = f.bind_source(self.db, w['id'], '1010.000001')
        self.assertEqual(bound['thread'], '1000.000001')
        with patch.object(f, 'api_identity', return_value='token'), \
             patch.object(f, 'verified_root', return_value='2000.000001'):
            with self.assertRaisesRegex(ValueError, 'existing_source_thread_differs'):
                f.bind_source(self.db, w['id'], '2000.000001')

    def test_confirmed_dead_owner_resumes_instead_of_queueing(self):
        w = self.register(owner_pid=123, owner_birth='registered', auto_recover=True)
        f.ingest(self.db, w['id'], [('D0123', self.msg())], 1100)
        with patch.object(f, 'pid_birth', return_value=None), patch.object(f, 'recover') as recovery:
            f.tick(self.db, w['id'], self.path, now=1100, runner=lambda *a, **kw: self.fail('dead owner should resume'))
            recovery.assert_called_once_with(self.db, w['id'], self.path)

    def test_failed_recovery_same_events_does_not_spawn_loop(self):
        w = self.register(owner_pid=123, owner_birth='registered', auto_recover=True)
        f.ingest(self.db, w['id'], [('D0123', self.msg())], 1100)
        with f.transaction(self.db):
            w = f.load(self.db, w['id'])
            w['recovery_events'] = [e['id'] for e in self.events(w)]
            f.save(self.db, w)
        with patch.object(f, 'pid_birth', return_value=None), patch.object(f, 'recover') as recovery:
            f.tick(self.db, w['id'], self.path, now=1100)
            recovery.assert_not_called()


if __name__ == '__main__':
    unittest.main()
