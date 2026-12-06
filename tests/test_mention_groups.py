import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from bale_gateway.mention_groups import MentionGroup, Snapshot, prometheus_rows, tagged_question
from test_gateway import adapter


def message(text, user=42, chat=700, *, bot=False, chat_type="group"):
    return SimpleNamespace(
        text=text, from_user=SimpleNamespace(id=user, is_bot=bot),
        chat=SimpleNamespace(id=chat, type=chat_type),
        message_id=9, reply_to_message=None,
    )


class Mentions(unittest.TestCase):
    def test_only_direct_mentions_from_authorized_humans(self):
        for msg in [
            message("یک هشدار برای سرویس دیگری آمد"),
            message("در مورد @test_hermes_bot_suffix"),
            message("@test_hermes_bot بررسی کن", bot=True),
            message("@test_hermes_bot بررسی کن", user=43),
            message("@test_hermes_bot بررسی کن", chat_type="private"),
        ]:
            with self.subTest(msg=msg):
                self.assertIsNone(tagged_question(msg, "test_hermes_bot", {"42"}))
        self.assertEqual(
            tagged_question(message("@Test_Hermes_Bot وضعیت؟"), "test_hermes_bot", {"42"}),
            "وضعیت؟",
        )


class GroupDelivery(unittest.IsolatedAsyncioTestCase):
    async def test_group_is_quiet_except_for_its_tagged_reply(self):
        a = adapter(mention_groups={"700": {}})
        a._bot = SimpleNamespace(username="test_hermes_bot", id=123)
        group = a._mention_groups["700"]
        group.answer = AsyncMock(return_value="نتیجه بررسی")
        with patch.object(type(a).__bases__[0], "send", new_callable=AsyncMock) as send:
            send.return_value = SimpleNamespace(success=True)
            for msg in [message("صحبت عادی"), message("هشدار", bot=True),
                        message("@test_hermes_bot وضعیت؟", chat=701),
                        message("@test_hermes_bot وضعیت؟", user=43)]:
                await a._handle_group_mention(SimpleNamespace(effective_message=msg), None)
            self.assertFalse((await a.send("700", "پیام خودکار")).success)
            send.assert_not_awaited()
            msg = message("@test_hermes_bot وضعیت؟")
            with patch.object(a, "_accept_update") as accepted:
                await a._handle_group_mention(SimpleNamespace(effective_message=msg), None)
                accepted.assert_called_once_with()
            group.answer.assert_awaited_once_with("وضعیت؟", "")
            send.assert_awaited_once_with("700", "نتیجه بررسی", reply_to="9")


class AlertEvidence(unittest.TestCase):
    def test_vector_keeps_only_expected_operational_labels(self):
        result = SimpleNamespace(structuredContent={"data": {"result": [
            {"metric": {"alertname": "Service_Down", "user_id": "99"}, "value": [123, "1"]}
        ]}})
        self.assertEqual(prometheus_rows(result), [
            {"labels": {"alertname": "Service_Down"}, "value": "1"}
        ])
        self.assertEqual(prometheus_rows(SimpleNamespace(structured_content={"data": []})), [])

    def test_recent_alert_is_available_after_resolution(self):
        group = MentionGroup({}, "")
        group.last_incident = Snapshot(1000, [{"labels": {"alertname": "Service_Down"}}], {"ready": []})
        group.latest = Snapshot(1060, [], {})
        with patch("bale_gateway.mention_groups.time", return_value=1090):
            context = group.context()
        self.assertEqual(context["status"], "current")
        self.assertEqual(context["firing"], [])
        self.assertEqual(context["last_seen_firing"], group.last_incident.alerts)
