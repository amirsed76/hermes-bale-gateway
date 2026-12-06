"""Small Bale specialization of the installed Hermes Telegram adapter.

V1 intentionally accepts private text/commands only. Authorization is fail-closed
and shared by message and button intake. No global Telegram environment mutation.
"""
import asyncio
import itertools
import logging
import secrets
from dataclasses import replace

from telegram.ext import Application, MessageHandler, CallbackQueryHandler, filters
from gateway.config import Platform
from gateway.platforms.base import SendResult
from gateway.platforms._shared import get_scoped_secret, platform_gate_env
from plugins.platforms.telegram.adapter import TelegramAdapter
from plugins.platforms.telegram.update_admission import TelegramApplication

from .client import BaleBot, request_pair, safe_error
from .mention_groups import MentionGroup, tagged_question

logger = logging.getLogger(__name__)


def parse_users(raw):
    if isinstance(raw, str): raw = raw.split(",")
    values = {str(v).strip() for v in raw or [] if str(v).strip()}
    if any(not v.isascii() or not v.isdigit() or int(v) <= 0 for v in values):
        raise ValueError("Bale allow_from must contain positive numeric user IDs; wildcards are forbidden")
    return frozenset(values)


def allowed_users(config):
    raw = config.extra.get("allow_from")
    return parse_users(raw if raw is not None else platform_gate_env("BALE_ALLOWED_USERS"))


def configured(config):
    return bool(getattr(config, "token", None) or get_scoped_secret("BALE_BOT_TOKEN", ""))


def build_adapter(config):
    token = config.token or get_scoped_secret("BALE_BOT_TOKEN", "")
    return BaleAdapter(replace(config, token=token, extra=dict(config.extra)))


class BaleAdapter(TelegramAdapter):
    def __init__(self, config):
        # Never mutate a shared config object or Telegram environment. Inherited
        # rich/draft/topic features require Telegram-only API calls.
        extra = dict(config.extra)
        extra.update(rich_messages=False, rich_drafts=False, reactions=False,
                     status_indicator=False, drop_pending_on_cold_boot=False,
                     unauthorized_dm_behavior="ignore", dm_topics=[])
        super().__init__(replace(config, extra=extra))
        self.platform = Platform("bale")
        self._allowed_users = allowed_users(config)
        self._mention_groups = {}
        for group_id, settings in extra.get("mention_groups", {}).items():
            if not str(group_id).removeprefix("-").isdecimal():
                raise ValueError("Bale mention_groups requires numeric chat IDs")
            self._mention_groups[str(group_id)] = MentionGroup(
                settings, get_scoped_secret("OPENAI_API_KEY", ""))
        self._mention_monitor_tasks = []
        self._approval_counter = itertools.count(secrets.randbits(40))
        self._reply_to_mode = "first"
        self._update_receipt_dir = self._update_receipt_dir / "bale"

    @property
    def name(self):
        return "Bale"

    def _authorized(self, user_id, chat_id, chat_type):
        user_id, chat_id = str(user_id or ""), str(chat_id or "")
        if str(chat_type) not in {"private", "dm"} or chat_id != user_id:
            return False
        if user_id not in self._allowed_users:
            return False
        if self._authorization_check is None:
            return True
        # The registered runner callback binds the owning profile per activity.
        # None/exception never falls back to another profile's allowlist.
        return self._is_sender_authorized(user_id, chat_type="dm", chat_id=chat_id) is True

    def _is_user_authorized_from_message(self, message):
        user = getattr(message, "from_user", None)
        chat = getattr(message, "chat", None)
        return not bool(getattr(user, "is_bot", False)) and self._authorized(
            getattr(user, "id", None), getattr(chat, "id", None), getattr(chat, "type", None))

    def _is_callback_user_authorized(self, user_id, *, chat_id=None, chat_type=None, **kwargs):
        return self._authorized(user_id, chat_id, chat_type)

    def _should_process_message(self, message, *, is_command=False):
        return self._is_user_authorized_from_message(message)

    def _source_from_message_for_auth(self, message):
        return self.build_source(chat_id=str(message.chat.id), chat_type="dm",
                                 user_id=str(message.from_user.id),
                                 user_name=message.from_user.full_name)

    def _effective_message_thread_id(self, message):
        return None  # Private Bale replies are reply anchors, never topics.

    def _reactions_enabled(self):
        return False

    def supports_draft_streaming(self, *args, **kwargs):
        return False

    def _start_post_connect_housekeeping(self):
        pass  # Telegram menus/topics/presence are not Bale's documented API.

    def _register_handlers(self, app):
        app.add_handler(MessageHandler(filters.ChatType.GROUPS & filters.TEXT, self._handle_group_mention))
        app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, self._handle_text_message))
        app.add_handler(MessageHandler(filters.COMMAND, self._handle_command))
        app.add_handler(CallbackQueryHandler(self._handle_bale_callback))
        app.add_handler(MessageHandler(~filters.TEXT, self._unsupported_media))

    async def _handle_group_mention(self, update, context):
        message = update.effective_message
        group = self._mention_groups.get(str(message.chat.id))
        if group is None:
            return
        question = tagged_question(message, self._bot.username, self._allowed_users)
        if question is None:
            return
        if not question:
            question = "آخرین وضعیت هشدارهای سرویس چیست؟"
        replied = message.reply_to_message
        previous = ""
        if replied and replied.from_user and replied.from_user.id == self._bot.id:
            previous = replied.text or ""
        async with group.lock:
            answer = await group.answer(question, previous)
            result = await super().send(str(message.chat.id), answer, reply_to=str(message.message_id))
        if result.success:
            self._accept_update()
        else:
            logger.warning("Bale mention reply could not be sent")

    async def send(self, chat_id, content, reply_to=None, metadata=None):
        if str(chat_id) in self._mention_groups:
            return SendResult(success=False, error="Bale group replies require an authorized mention")
        return await super().send(chat_id, content, reply_to, metadata)

    async def disconnect(self):
        for task in self._mention_monitor_tasks:
            task.cancel()
        await asyncio.gather(*self._mention_monitor_tasks, return_exceptions=True)
        self._mention_monitor_tasks.clear()
        await super().disconnect()

    async def _unsupported_media(self, update, context):
        msg = update.effective_message
        if msg and self._is_user_authorized_from_message(msg):
            await self.send(str(msg.chat.id), "نسخهٔ فعلی این اتصال پیام متنی می‌پذیرد؛ لطفاً درخواستت را بنویس.")

    async def _handle_bale_callback(self, update, context):
        query = update.callback_query
        if not query or not query.message or not query.from_user:
            return
        if not self._is_callback_user_authorized(str(query.from_user.id),
                chat_id=str(query.message.chat.id), chat_type=str(query.message.chat.type)):
            await query.answer(text="دسترسی مجاز نیست.")
            return
        data = str(query.data or "")
        # No Gmail script execution / updater filesystem commands from inherited
        # optional callbacks. Approval, clarify and model/choice pickers remain.
        if data in {"mb", "mx"} or data.startswith(("ea:", "sc:", "cl:", "cp:", "mp:", "mpg:", "mpv:", "mm:", "mg:", "mc:", "mx:")):
            await super()._handle_callback_query(update, context)
        else:
            await query.answer(text="این دکمه پشتیبانی نمی‌شود.")

    async def connect(self, *, is_reconnect=False):
        if not self.config.token or not self._allowed_users:
            self._set_fatal_error("bale_config", "Bale token and explicit allowed user IDs are required", retryable=False)
            return False
        if not self._acquire_platform_lock("bale-bot-token", self.config.token, "Bale bot token"):
            return False
        self._polling_teardown_started = False
        self._webhook_mode = False
        try:
            request, updates = request_pair()
            updates = self._instrument_polling_request(updates)
            bot = BaleBot(self.config.token, request=request, get_updates_request=updates)
            self._app = Application.builder().bot(bot).application_class(
                TelegramApplication, {"adapter": self}).build()
            self._bot = self._app.bot
            self._register_handlers(self._app)
            await asyncio.wait_for(self._app.initialize(), timeout=35)
            await self._app.start()
            await self._start_polling_mode(is_reconnect=is_reconnect)
            self._mark_connected()
            self._note_bot_username(self._bot.username)
            self._mention_monitor_tasks = [
                asyncio.create_task(group.poll()) for group in self._mention_groups.values()
            ]
            self._restart_task_attr("_polling_heartbeat_task", self._polling_heartbeat_loop())
            logger.info("Bale connected via long polling")
            return True
        except asyncio.CancelledError:
            await self.disconnect()
            raise
        except Exception as exc:
            # Token-shaped values are removed before logs or runtime status.
            error = safe_error(exc, self.config.token)
            logger.error("Bale connection failed: %s", error)
            await self.disconnect()
            self._set_fatal_error("bale_connect", error, retryable=not self._looks_like_auth_error(exc))
            return False


async def standalone_send(config, chat_id, message, *, thread_id=None,
                          media_files=None, force_document=False):
    if str(chat_id) not in allowed_users(config):
        return {"error": "Bale destination is not in the explicit owner allowlist"}
    if thread_id is not None or media_files:
        return {"error": "Standalone Bale delivery currently supports private text only"}
    token = config.token or get_scoped_secret("BALE_BOT_TOKEN", "")
    if not token:
        return {"error": "BALE_BOT_TOKEN is not configured"}
    request, updates = request_pair()
    try:
        async with BaleBot(token, request=request, get_updates_request=updates) as bot:
            # Use a fully constructed adapter: no uninitialized __new__ formatter.
            adapter = BaleAdapter(replace(config, token=token, extra=dict(config.extra)))
            adapter._bot = bot
            result = await adapter.send(str(chat_id), message, metadata={"notify": True})
            return {"success": True, "platform": "bale", "chat_id": str(chat_id),
                    "message_id": result.message_id} if result.success else {"error": result.error}
    except Exception as exc:
        return {"error": safe_error(exc, token)}


def register(ctx):
    ctx.register_platform(
        name="bale", label="Bale", adapter_factory=build_adapter,
        check_fn=lambda: True, is_connected=configured,
        required_env=["BALE_BOT_TOKEN"], allowed_users_env="BALE_ALLOWED_USERS",
        standalone_sender_fn=standalone_send, max_message_length=4096,
        allow_update_command=False, emoji="💬",
        platform_hint="You are replying in Bale. Use concise, readable text; avoid tables and HTML.",
    )
