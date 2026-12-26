"""Offline regression tests for the consented OFX email campaign."""
from datetime import datetime
import io
import json
from pathlib import Path
import re
import smtplib
import tempfile
import unittest
from unittest.mock import Mock, patch
from urllib.parse import urlsplit

import campaign
import ofx_bot
import server


REFERRAL = 'https://my.orocapitalgroup.com/rx?ca=TEST?0/EX'
ADDRESS = '100 Main Street, Example Town, USA'
SENDER = 'sender@example.org'
PERSON = 'reader@example.org'
WEB = 'https://example.org/ofx/'
ONE_CLICK = b'List-Unsubscribe=One-Click'
FORM = 'application/x-www-form-urlencoded'
DAY = 86400
WEEK = 7 * DAY


class SuddenStop(BaseException):
    """Simulate abrupt termination after SMTP submission and before receipt."""


class CampaignTests(unittest.TestCase):
    def setUp(self):
        for target in ('socket.create_connection', 'socket.socket.connect', 'smtplib.SMTP', 'smtplib.SMTP_SSL'):
            guard = patch(target, side_effect=AssertionError('No network is permitted'))
            guard.start()
            self.addCleanup(guard.stop)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'contacts.db'
        self.cfg = dict(key='K'*64, password='dummy', url=WEB, sender=SENDER,
                        campaign=dict(referral=REFERRAL, address=ADDRESS,
                                      revision='fixture-v1', enabled=True))
        self.start = int(datetime(2026, 12, 27, 11, tzinfo=campaign.TEHRAN).timestamp())
        self.clock = Mock(return_value=self.start - 120)
        time_patch = patch.object(server, 'now', self.clock)
        time_patch.start()
        self.addCleanup(time_patch.stop)
        self.client = Mock()
        self.client.send_message.return_value = {}
        self.smtp = Mock(return_value=self.client)
        self.db = None
        self.addCleanup(self.close)
        self.open()

    def close(self):
        if self.db is not None:
            self.db.c.close()
            self.db = None

    def open(self):
        self.close()
        self.db = server.Store(self.path, self.cfg)
        self.worker = self.db.campaign
        if self.worker is not None:
            self.worker.smtp = self.smtp
        self.app = server.make_app(self.db)

    def enroll(self, email=PERSON, lang='en', actor=None):
        data = dict(email=email, consent=True, lang=lang)
        if actor is not None:
            data['actor'] = actor
        self.assertEqual(self.db.request('subscribe', data, actor is not None, 'fixture-'+email), 202)
        sent = []
        self.assertTrue(self.db.work(lambda *args: sent.append(args)))
        self.assertEqual(sent[0][1], email)
        self.assertEqual(self.db.confirm(sent[0][-2], actor), 'subscribe')

    def at(self, delta=0):
        self.clock.return_value = self.start + delta
        return self.worker.work()

    def status(self):
        return self.worker.control('status')

    def message(self):
        return self.client.send_message.call_args.args[0]

    def request(self, path, body=None, key=False, origin=None):
        data = json.dumps(body).encode() if isinstance(body, dict) else body or b''
        env = dict(PATH_INFO=path, REQUEST_METHOD='GET' if body is None else 'POST',
                   CONTENT_LENGTH=str(len(data)), CONTENT_TYPE='application/json' if isinstance(body, dict) else FORM,
                   **{'wsgi.input': io.BytesIO(data)})
        if key:
            env['HTTP_X_OFX_KEY'] = self.cfg['key']
        if origin:
            env['HTTP_ORIGIN'] = origin
        result = []
        out = b''.join(self.app(env, lambda status, headers: result.append(int(status.split()[0]))))
        return result[0], out

    def command(self, action):
        code, raw = self.request('/internal/campaign', {'action': action}, key=True)
        self.assertEqual(code, 200)
        return json.loads(raw)

    def test_only_confirmed_current_scope(self):
        self.assertEqual(self.db.request('subscribe', {'email': PERSON}, False, 'ip'), 400)
        self.assertEqual(self.db.request('subscribe', {'email': PERSON, 'consent': True}, False, 'ip'), 202)
        self.assertTrue(self.db.work(lambda *args: None))
        self.assertEqual(self.db.stats()['pending'], 1)
        with self.db.c:
            for i, fields in enumerate(({'policy':'unknown'}, {'source':'import'}, {'lang':'unknown'},
                                        {'requested':0}, {'confirmed':self.start+50},
                                        {'requested':self.start-1020}, {'email':'invalid'})):
                row = dict(email=f'invalid{i}@example.org', source='web', lang='en',
                           requested=self.start-150, confirmed=self.start-120, policy='ofx-email-v1')
                row.update(fields)
                self.db.c.execute('INSERT INTO active (email,source,lang,requested,confirmed,policy) '
                                  'VALUES (:email,:source,:lang,:requested,:confirmed,:policy)', row)
        self.assertFalse(self.at())
        self.assertEqual(self.status()['eligible'], 0)
        self.smtp.assert_not_called()

    def test_eight_distinct_weekly_lessons(self):
        self.enroll()
        self.assertFalse(self.at(-1))
        subjects = set()
        links = set()
        for i in range(8):
            if i:
                self.assertFalse(self.at(i*WEEK - 1))
            self.assertTrue(self.at(i*WEEK))
            self.assertFalse(self.at(i*WEEK + 60))
            msg = self.message()
            self.assertEqual(str(msg['To']), PERSON)
            self.assertIsNone(msg['Bcc'])
            self.assertIsNone(msg['Cc'])
            subjects.add(str(msg['Subject']))
            stop = str(msg['List-Unsubscribe']).strip('<>')
            self.assertTrue(stop.startswith(WEB+'stop/'))
            self.assertEqual(msg['List-Unsubscribe-Post'], ONE_CLICK.decode())
            links.add(stop)
            for subtype in ('plain', 'html'):
                body = msg.get_body(preferencelist=(subtype,)).get_content()
                for expected in (stop, REFERRAL, SENDER, ADDRESS):
                    self.assertIn(expected, body)
            self.open()
        self.assertEqual(len(subjects), 8)
        self.assertEqual(len(links), 8)
        self.assertFalse(self.at(8*WEEK))
        self.assertEqual(self.status()['sent'], 8)
        self.assertEqual(self.status()['eligible'], 0)
        self.assertEqual(self.client.send_message.call_count, 8)

    def test_pause_resume_and_private_preview(self):
        self.enroll()
        self.assertEqual(self.request('/internal/campaign', {'action':'pause'})[0], 404)
        self.assertTrue(self.command('status')['enabled'])
        preview = self.command('preview')['preview']
        self.assertIn(REFERRAL, preview)
        self.assertIn('[Unsubscribe]', preview)
        self.assertNotIn(PERSON, preview)
        self.assertNotIn(ADDRESS, preview)
        self.assertNotIn(SENDER, preview)
        self.assertIn('تبلیغات', preview)
        self.assertFalse(self.command('pause')['enabled'])
        self.open()
        self.assertFalse(self.at(300))
        self.assertEqual(self.command('status')['next'], 'paused')
        self.smtp.assert_not_called()
        self.assertTrue(self.command('resume')['enabled'])
        self.assertFalse(self.worker.work())
        self.assertTrue(self.at(DAY))
        self.assertEqual(self.client.send_message.call_count, 1)

    def test_pending_removal_blocks_sending(self):
        self.enroll()
        self.assertEqual(self.status()['eligible'], 1)
        self.assertEqual(self.db.request('unsubscribe', {'email':PERSON}, False, 'local'), 202)
        self.assertFalse(self.at())
        self.assertEqual(self.status()['eligible'], 0)
        self.smtp.assert_not_called()
        self.assertTrue(self.at(901))

    def test_native_unsubscribe_and_reconsent(self):
        self.enroll()
        self.assertTrue(self.at())
        link = str(self.message()['List-Unsubscribe']).strip('<>')
        path = urlsplit(link).path
        self.assertRegex(path, r'^/ofx/stop/[A-Za-z0-9_-]{32}$')
        self.assertNotIn(path.rsplit('/',1)[1], '\n'.join(self.db.c.iterdump()))
        code, page = self.request(path)
        self.assertEqual(code, 200)
        self.assertIn(b'<form', page)
        self.assertNotIn(PERSON.encode(), page)
        self.assertEqual(self.request(path, b'accept=yes')[0], 400)
        self.assertEqual(self.db.stats()['active'], 1)
        self.assertEqual(self.request(path, ONE_CLICK)[0], 200)
        self.assertEqual(self.request(path, ONE_CLICK)[0], 410)
        self.assertEqual(self.db.stats()['unsubscribed'], 1)
        self.assertNotIn(PERSON, '\n'.join(self.db.c.iterdump()))
        self.clock.return_value += 60
        self.enroll()
        self.assertEqual(self.request(path, ONE_CLICK)[0], 410)
        self.assertFalse(self.at(DAY))
        self.assertTrue(self.at(WEEK))

    def test_telegram_stop_with_real_private_handler(self):
        self.cfg['url'] = ''
        self.open()
        self.enroll(lang='fa', actor='601')
        self.assertTrue(self.at())
        msg = self.message()
        self.assertIsNone(msg['List-Unsubscribe'])
        self.assertIn('تبلیغات', str(msg['Subject']))
        plain = msg.get_body(preferencelist=('plain',)).get_content()
        token = re.search(re.escape(campaign.TELEGRAM) + r'([A-Za-z0-9_-]{32})', plain)[1]
        self.assertEqual(self.request('/internal/stop', {'token':token})[0], 404)
        self.assertEqual(self.db.stats()['active'], 1)
        replies = []
        def internal(action, body):
            return self.request('/internal/'+action, body, key=True)[0], {}
        message = {'chat':{'type':'private','id':601},'from':{'id':601,'is_bot':False},
                   'date':self.start,'text':'/start stop_'+token}
        with patch.object(ofx_bot, '_post', side_effect=internal):
            self.assertTrue(ofx_bot.handle(message, datetime.fromtimestamp(self.start,campaign.TEHRAN),
                                           781, lambda method,**kw: replies.append(kw)))
        self.assertTrue(replies[0]['protect_content'])
        self.assertNotIn(token, replies[0]['text'])
        self.assertEqual(self.db.stats()['active'], 0)
        self.assertEqual(self.request('/internal/stop', {'token':token}, key=True)[0], 410)
        self.assertFalse(self.at(WEEK))

    def test_stop_during_smtp_handshake(self):
        self.enroll()
        self.assertTrue(self.at())
        token = str(self.message()['List-Unsubscribe']).strip('<>').rsplit('/',1)[1]
        def stop_before_submission(_):
            self.assertTrue(self.worker.stop(token))
            return self.client
        self.smtp.side_effect = stop_before_submission
        self.assertFalse(self.at(WEEK))
        self.assertEqual(self.db.stats()['active'], 0)
        self.assertEqual(self.client.send_message.call_count, 1)

    def test_crash_recovery_does_not_send_twice(self):
        self.enroll()
        self.client.send_message.side_effect = SuddenStop()
        with self.assertRaises(SuddenStop):
            self.at()
        self.open()
        self.assertEqual(self.status()['uncertain'], 1)
        self.assertEqual(self.status()['sent'], 0)
        self.assertFalse(self.at(WEEK))
        self.assertEqual(self.client.send_message.call_count, 1)

    def failure(self, error, state, pause):
        self.enroll()
        self.client.send_message.side_effect = error
        self.at()
        self.open()
        stats = self.status()
        self.assertEqual(stats[state], 1)
        self.assertEqual(stats['enabled'], not pause)
        self.assertEqual(stats['sent'], 0)
        self.worker.control('resume')
        self.assertFalse(self.at(WEEK))
        self.assertEqual(self.client.send_message.call_count, 1)

    def test_uncertain_smtp_disconnect(self):
        self.failure(smtplib.SMTPServerDisconnected('Lost receipt'), 'uncertain', True)

    def test_recipient_refused(self):
        self.failure(smtplib.SMTPRecipientsRefused({PERSON:(550,b'rejected')}), 'failed', False)

    def test_smtp_response_error(self):
        self.failure(smtplib.SMTPDataError(451,b'unavailable'), 'failed', True)

    def test_auth_failure_before_submission(self):
        self.enroll()
        self.smtp.side_effect = smtplib.SMTPAuthenticationError(535, b'test')
        self.assertFalse(self.at())
        self.assertFalse(self.status()['enabled'])
        self.assertEqual(self.status()['sent'], 0)
        self.client.send_message.assert_not_called()

    def test_daily_cap_and_one_minute_spacing(self):
        self.assertEqual(campaign.MAX_DAILY, 100)
        for i in range(101):
            self.enroll(email=f'person{i}@example.org')
        self.assertTrue(self.at())
        self.assertFalse(self.at(59))
        for i in range(1,100):
            self.assertTrue(self.at(60*i))
        self.assertFalse(self.at(6000))
        self.assertEqual(self.status()['sent'],100)
        self.assertTrue(self.at(DAY))
        self.assertEqual(self.status()['sent'],101)

    def test_window_ends_at_18_tehran(self):
        self.enroll()
        self.assertFalse(self.at(7*3600))
        self.assertTrue(self.at(DAY))

    def test_preexisting_opt_in_and_pending_contact_after_upgrade(self):
        self.cfg.pop('campaign')
        self.open()
        self.enroll()
        self.assertEqual(self.db.request('subscribe', {'email':'pending@example.org','consent':True},
                                         False, 'test'), 202)
        self.cfg['campaign'] = dict(referral=REFERRAL, address=ADDRESS,
                                    revision='fixture-v2', enabled=False)
        self.open()
        self.assertFalse(self.at())
        self.assertEqual(self.status()['eligible'], 1)
        self.command('resume')
        self.assertTrue(self.at(DAY))
        self.assertEqual(self.message()['To'], PERSON)
        self.assertFalse(self.at(DAY+60))

    def test_rejects_malformed_setup_before_sending(self):
        for field, value in (('referral', 'invalid'), ('address', ''), ('enabled', 'yes')):
            with self.subTest(field=field):
                cfg = dict(self.cfg, campaign={**self.cfg['campaign'],field:value})
                with self.assertRaises(ValueError):
                    campaign.check_config(cfg)
        self.smtp.assert_not_called()


if __name__ == '__main__':
    unittest.main()
