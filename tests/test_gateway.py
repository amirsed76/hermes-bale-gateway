import asyncio
import json
import os
import logging
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from telegram import Chat, Message, User, Update, InlineKeyboardMarkup, InlineKeyboardButton
from telegram.request import BaseRequest
from gateway.config import Platform, PlatformConfig
from gateway.platform_registry import platform_registry, PlatformEntry
from gateway.platforms._shared import get_scoped_secret
from agent import secret_scope
from bale_gateway.adapter import BaleAdapter, allowed_users, build_adapter, register, standalone_send
from bale_gateway.client import BaleBot, normalize_payload, safe_error, API_URL, FILE_URL, TokenFilter
from bale_gateway.formatting import render_text


class CaptureContext:
    def register_platform(self, **kwargs):
        platform_registry.register(PlatformEntry(**kwargs))


register(CaptureContext())


def adapter(ids=None, **extra):
    extra["allow_from"] = ["42"] if ids is None else ids
    return BaleAdapter(PlatformConfig(token="123456:dummy-review-token", extra=extra))


class RecordingRequest(BaseRequest):
    def __init__(self): self.calls = []
    @property
    def read_timeout(self): return 1
    async def initialize(self): pass
    async def shutdown(self): pass
    async def do_request(self, url, method, request_data=None, **kwargs):
        endpoint = url.rsplit("/", 1)[-1]
        payload = request_data.parameters if request_data else {}
        self.calls.append((endpoint, payload))
        if endpoint == "getMe":
            result = {"id": 123456, "is_bot": True, "first_name": "Hermes", "username": "test_hermes_bot"}
        elif endpoint == "getUpdates":
            await asyncio.sleep(0.01)
            result = []
        elif endpoint in {"sendMessage", "editMessageText"}:
            result = {"message_id": 1, "date": 1, "chat": {"id": 42, "type": "private"}, "text": payload.get("text", "")}
        else: result = True
        return 200, json.dumps({"ok": True, "result": result}).encode()


class FormattingTests(unittest.TestCase):
    def test_short_response_round_trip(self):
        a = adapter()
        for text in ["سلام! ببخشید که بررسی وسطش قطع شد.", "a_b.py = 2 + 3", "C:\\Users\\me\\file.txt", "ایموجی 😊 و (پرانتز)"]:
            with self.subTest(text=text):
                self.assertEqual(render_text(a.format_message(text), "MarkdownV2"), text)

    def test_code_and_links_preserve_payload(self):
        self.assertEqual(render_text("```python\nprint('a_b')\n```", "MarkdownV2"), "print('a_b')\n")
        self.assertEqual(render_text(r"`C:\\Users\\me\_x`", "MarkdownV2"), "C:\\Users\\me\\_x")
        self.assertEqual(render_text(r"[docs](https://example.com/a\))", "MarkdownV2"), "docs (https://example.com/a))")

    def test_html_approval_and_plain_backslashes(self):
        self.assertEqual(render_text("<b>Approve</b>\n<pre>echo &lt;hello&gt; &amp; x_y</pre>", "HTML"), "Approve\necho <hello> & x_y")
        self.assertEqual(render_text(r"C:\Users\me\file.txt"), r"C:\Users\me\file.txt")

    def test_unsupported_parse_mode_is_not_silently_sent(self):
        with self.assertRaises(ValueError): render_text("text", "Markdown")

    def test_credentials_are_redacted(self):
        token = "123456:abcdefghijklmno"
        self.assertNotIn(token, safe_error(f"https://tapi.bale.ai/bot{token}/getMe", token))
        record=logging.LogRecord("httpx",logging.INFO,"",0,"HTTP Request: %s",(f"https://tapi.bale.ai/bot{token}/getMe",),None)
        TokenFilter().filter(record)
        self.assertNotIn(token,record.getMessage())


class AuthTests(unittest.TestCase):
    def test_empty_and_wildcard_allowlists(self):
        self.assertFalse(adapter([])._authorized("42", "42", "dm"))
        with self.assertRaises(ValueError): adapter(["*"])

    def test_same_policy_for_messages_and_callbacks(self):
        a = adapter()
        for uid, cid, kind, expected in [(42,42,"private",True),(7,7,"private",False),(42,7,"private",False),(42,-5,"group",False)]:
            msg = SimpleNamespace(from_user=SimpleNamespace(id=uid,is_bot=False), chat=SimpleNamespace(id=cid,type=kind))
            with self.subTest(uid=uid,cid=cid,kind=kind):
                self.assertEqual(a._is_user_authorized_from_message(msg), expected)
                self.assertEqual(a._is_callback_user_authorized(str(uid),chat_id=str(cid),chat_type=kind), expected)

    def test_runner_deny_unknown_or_error_never_falls_back(self):
        a = adapter()
        for result in [False,None,"yes"]:
            a.set_authorization_check(lambda *args,**kwargs:result)
            if result is False:
                self.assertFalse(a._authorized("42","42","dm"))
            else:
                with self.assertLogs(level="WARNING"):
                    self.assertFalse(a._authorized("42","42","dm"))
        def fail(*args,**kwargs): raise ValueError("test auth failure")
        a.set_authorization_check(fail)
        with self.assertLogs(level="WARNING"):
            self.assertFalse(a._authorized("42","42","dm"))

    def test_profiles_do_not_borrow_tokens_or_allowlists(self):
        with patch.dict(os.environ,{"BALE_ALLOWED_USERS":"999","BALE_BOT_TOKEN":"wrong-profile"},clear=True), patch.object(secret_scope,"is_multiplex_active",return_value=True):
            for own_users, own_token in [("42","profile-A"),("77","profile-B"),("42","profile-A")]:
                binding = secret_scope.set_secret_scope({"BALE_ALLOWED_USERS":own_users,"BALE_BOT_TOKEN":own_token})
                try:
                    cfg = PlatformConfig()
                    self.assertEqual(allowed_users(cfg),frozenset({own_users}))
                    self.assertEqual(build_adapter(cfg).config.token,own_token)
                    self.assertFalse(build_adapter(cfg)._authorized("999","999","dm"))
                finally: secret_scope.reset_secret_scope(binding)
            binding=secret_scope.set_secret_scope({})
            try:
                self.assertFalse(allowed_users(PlatformConfig()))
                self.assertFalse(build_adapter(PlatformConfig()).config.token)
            finally:secret_scope.reset_secret_scope(binding)

    def test_original_config_is_not_mutated(self):
        cfg=PlatformConfig(token="dummy",extra={"allow_from":["42"],"rich_messages":True})
        a=BaleAdapter(cfg)
        self.assertTrue(cfg.extra["rich_messages"])
        self.assertFalse(a.config.extra["rich_messages"])
        self.assertEqual(a.platform.value,"bale")


class DeliveryTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.request=RecordingRequest()
        self.bot=BaleBot("123456:dummy-review-token",request=self.request,get_updates_request=RecordingRequest())
        await self.bot.initialize()
        self.a=adapter()
        self.a._bot=self.bot
        self.a.send_typing=AsyncMock()

    async def asyncTearDown(self): await self.bot.shutdown()

    def sent(self): return [p for method,p in self.request.calls if method=="sendMessage"]

    async def test_long_answer_real_wire_payloads(self):
        result=await self.a.send("42","سلام! متن طولانی. "*700, reply_to="9",metadata={"notify":True})
        self.assertTrue(result.success,result.error)
        sent=self.sent()
        self.assertGreater(len(sent),1)
        for p in sent:
            self.assertNotIn("parse_mode",p)
            self.assertNotIn("\\",p["text"])
            self.assertLessEqual(len(p["text"].encode("utf-16-le"))//2,4096)
        self.assertEqual(sent[0]["reply_to_message_id"],9)

    async def test_exec_and_slash_approval_formatting(self):
        for result in [await self.a.send_exec_approval("42","echo hello","session"),
                       await self.a.send_slash_confirm("42","New","Start *fresh*.","session","c1")]:
            self.assertTrue(result.success,result.error)
        for p in self.sent():
            self.assertNotIn("parse_mode",p)
            self.assertNotIn("<b>",p["text"])
            self.assertNotIn("\\.",p["text"])
            self.assertIn("reply_markup",p)

    async def test_edit_path_uses_same_normalization(self):
        await self.bot.edit_message_text("سلام\\!",chat_id=42,message_id=1,parse_mode="MarkdownV2")
        p=[p for name,p in self.request.calls if name=="editMessageText"][-1]
        self.assertEqual(p["text"],"سلام!")
        self.assertNotIn("parse_mode",p)

    async def test_unknown_api_is_rejected_without_request(self):
        before=len(self.request.calls)
        with self.assertRaises(ValueError): await self.bot._post("setMyCommands",{"commands":[]})
        self.assertEqual(before,len(self.request.calls))

    async def test_unauthorized_callback_cannot_execute(self):
        q=SimpleNamespace(from_user=SimpleNamespace(id=7),message=SimpleNamespace(chat=SimpleNamespace(id=7,type="private")),data="ea:always:1",answer=AsyncMock())
        with patch.object(self.a.__class__.__bases__[0],"_handle_callback_query",new_callable=AsyncMock) as parent:
            await self.a._handle_bale_callback(SimpleNamespace(callback_query=q),None)
            parent.assert_not_awaited()
        q.answer.assert_awaited_once()

    async def test_standalone_delivery_works_and_cannot_send_to_strangers(self):
        requests=(RecordingRequest(),RecordingRequest())
        with patch("bale_gateway.adapter.request_pair",return_value=requests):
            result=await standalone_send(PlatformConfig(token="123456:dummy-review-token",extra={"allow_from":["42"]}),"42","سلام!")
        self.assertTrue(result.get("success"),result)
        self.assertTrue(any(name=="sendMessage" for name,p in requests[0].calls))
        result=await standalone_send(PlatformConfig(extra={"allow_from":["42"]}),"99","hi")
        self.assertIn("error",result)

    async def test_api_hosts_are_fixed_and_file_prefix_correct(self):
        self.assertTrue(self.bot.base_url.startswith(API_URL))
        self.assertTrue(self.bot.base_file_url.startswith(FILE_URL))
        self.assertFalse(self.bot.local_mode)

    async def test_connection_intake_deduplication_and_shutdown(self):
        a = adapter()
        received = AsyncMock(return_value="پاسخ تست!")
        a.set_message_handler(received)
        a.set_authorization_check(lambda *args,**kwargs:True)
        pair = RecordingRequest(),RecordingRequest()
        with patch("bale_gateway.adapter.request_pair",return_value=pair), patch.object(a,"_acquire_platform_lock",return_value=True):
            try:
                self.assertTrue(await a.connect())
                for uid, update_id in [(7,100),(42,101),(42,101)]:
                    update = Update.de_json({"update_id":update_id,"message":{
                        "message_id":update_id,"date":1,"chat":{"id":uid,"type":"private"},
                        "from":{"id":uid,"is_bot":False,"first_name":"Owner"},"text":"سلام"}},a._bot)
                    await a._app.process_update(update)
                for _ in range(100):
                    if received.await_count: break
                    await asyncio.sleep(0.01)
                self.assertEqual(received.await_count,1)
                event=received.await_args.args[0]
                self.assertEqual(event.source.platform.value,"bale")
                self.assertEqual(event.source.user_id,"42")
                for _ in range(100):
                    if any(name=="sendMessage" for name,p in pair[0].calls): break
                    await asyncio.sleep(0.01)
                self.assertTrue(any(name=="sendMessage" for name,p in pair[0].calls))
            finally:
                await a.disconnect()
        self.assertFalse(a._app)


if __name__=="__main__": unittest.main()
