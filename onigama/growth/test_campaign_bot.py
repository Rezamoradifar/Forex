"""Owner campaign command tests with no network calls."""
import datetime
import json
import os
import unittest
from unittest.mock import Mock, patch

import ofx_bot as bot


class Controls(unittest.TestCase):
    def setUp(self):
        self.now = datetime.datetime.now(datetime.timezone.utc)
        self.owner = 179523
        self.api = Mock()
        self.status = dict(enabled=True, eligible=8, sent=5, failed=1, uncertain=2,
                           next="2026-12-27 11:00",
                           preview="Market overview\nمرور بازار",
                           ignored="private@example.org")
        bot._prompts.clear()

    def send(self, command, uid=None, **extra):
        uid = self.owner if uid is None else uid
        msg = {"from": dict(id=uid, is_bot=False, language_code="en"),
               "chat": dict(type="private", id=uid),
               "text": command, "date": int(self.now.timestamp())}
        return bot.handle({**msg, **extra}, self.now, self.owner, self.api)

    @patch.object(bot, "_post")
    def test_owner(self, post):
        for command, action in [("/campaign", "status"), ("/campaignpreview", "preview"),
                                ("/campaignpause", "pause"), ("/campaignresume", "resume")]:
            enabled = action != "pause"
            post.return_value = (200, {**self.status, "enabled": enabled,
                                       "next": self.status["next"] if enabled else "paused"})
            self.assertTrue(self.send(command + "@Onigama_bot"))
            post.assert_called_once_with("campaign", {"action": action})
            self.api.assert_called_once()
            self.assertEqual(self.api.call_args.args, ("sendMessage",))
            kw = self.api.call_args.kwargs
            self.assertEqual(kw["chat_id"], self.owner)
            self.assertNotIn("parse_mode", kw)
            self.assertTrue(kw["protect_content"])
            self.assertNotIn("private@example.org", kw["text"])
            self.assertIn("Enabled" if enabled else "Paused", kw["text"])
            for part in ("Eligible  8", "Sent  5", "Failed  1", "Unknown delivery  2",
                         "2026-12-27 11:00" if enabled else "paused"):
                self.assertIn(part, kw["text"])
            self.assertEqual(action == "preview", self.status["preview"] in kw["text"])
            post.reset_mock()
            self.api.reset_mock()

    @patch.object(bot, "_post")
    def test_removal_deep_link(self, post):
        token = "Ab_-0123" * 4
        for status, phrase in ((200, "cancelled"), (410, "expired"), (503, "unavailable")):
            post.return_value = (status, {})
            self.assertTrue(self.send("/start@Onigama_bot stop_" + token, uid=120))
            post.assert_called_once_with("stop", {"token": token})
            self.api.assert_called_once()
            kwargs = self.api.call_args.kwargs
            self.assertEqual(kwargs["chat_id"], 120)
            self.assertTrue(kwargs["protect_content"])
            self.assertIn(phrase, kwargs["text"])
            self.assertNotIn(token, repr(kwargs))
            post.reset_mock()
            self.api.reset_mock()

    @patch.object(bot, "_post")
    def test_invalid_removal_never_falls_through(self, post):
        token = "Ab_-0123" * 4
        message = "/start stop_" + token
        for kw in (dict(chat=dict(type="channel", id=self.owner)), dict(forward_date=17),
                   dict(date=1), dict(via_bot={"id": 13}), dict(chat=dict(type="private", id=11))):
            self.assertTrue(self.send(message, **kw))
        self.api.assert_not_called()
        for value in ("", token[:-1], token+"x", token[:-1]+"!", token+" extra"):
            self.assertTrue(self.send("/start stop_" + value))
            self.assertIn("invalid", self.api.call_args.kwargs["text"])
            self.assertNotIn(token, repr(self.api.call_args.kwargs))
        post.assert_not_called()
        self.assertFalse(self.send("/start sponsor"))

    @patch.object(bot, "_post")
    def test_denial(self, post):
        for command in bot._CAMPAIGN:
            for kw in (dict(uid=129), dict(chat=dict(type="group", id=self.owner)),
                       dict(chat=dict(type="private", id=11)), dict(date=1),
                       dict(forward_origin={"type": "user"}), dict(forward_date=17),
                       dict(via_bot={"id": 13}), {"from": dict(id=self.owner, is_bot=True)}):
                self.send(command, **kw)
        self.api.assert_not_called()
        self.send("/campaignresume arbitrary")
        post.assert_not_called()

    @patch.object(bot, "_post")
    def test_no_sensitive_or_malformed_preview(self, post):
        for patch_fields in (dict(eligible=True), dict(sent=-1), dict(enabled="True"),
                             dict(next="contact@example.org"), dict(preview="token=secret"),
                             dict(preview=""), dict(preview="x" * 2701),
                             dict(preview="Email test@example.org today.")):
            post.return_value = (200, {**self.status, **patch_fields})
            self.send("/campaignpreview")
            self.assertIn("unavailable", self.api.call_args.kwargs["text"])

    @patch.dict(os.environ, {"OFX_LEADS_KEY": "localhost-test"})
    @patch.object(bot, "HTTPConnection")
    def test_bilingual_json_loopback(self, connection):
        conn = connection.return_value
        response = conn.getresponse.return_value.__enter__.return_value
        response.status = 200
        self.status["preview"] = "English\n" + "بازار " * 390
        payload = json.dumps(self.status).encode()
        self.assertGreater(len(payload), 4097)
        response.read.side_effect = lambda limit: payload[:limit]
        self.send("/campaignpreview")
        connection.assert_called_once_with("127.0.0.1", 18764, timeout=4)
        call = conn.request.call_args.args
        self.assertEqual(call[:2], ("POST", "/internal/campaign"))
        self.assertEqual(json.loads(call[2]), {"action": "preview"})
        self.assertEqual(call[3]["X-OFX-Key"], "localhost-test")
        self.assertIn(self.status["preview"], self.api.call_args.kwargs["text"])


if __name__ == "__main__":
    unittest.main()
