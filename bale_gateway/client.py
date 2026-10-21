"""One Bale API boundary for all inherited Telegram message paths."""
import re
import logging
from telegram.ext import ExtBot
from telegram.request import HTTPXRequest
from .formatting import render_text

API_URL = "https://tapi.bale.ai/bot"
FILE_URL = "https://tapi.bale.ai/file/bot"

# Deliberately only the documented API needed by the personal gateway. Sending
# Telegram-only calls is an explicit failure, never a fallback to Telegram.
METHODS = {
    "getMe", "getUpdates", "deleteWebhook", "getWebhookInfo", "sendMessage",
    "editMessageText", "editMessageReplyMarkup", "deleteMessage",
    "answerCallbackQuery", "sendChatAction", "getFile", "sendPhoto",
    "sendDocument", "sendAudio", "sendVoice", "sendVideo", "sendAnimation",
}
TELEGRAM_ONLY_FIELDS = {
    "parse_mode", "entities", "caption_entities", "link_preview_options",
    "disable_web_page_preview", "disable_notification", "protect_content",
    "message_thread_id", "direct_messages_topic_id", "business_connection_id",
    "allow_paid_broadcast", "message_effect_id", "reply_parameters",
    "allow_sending_without_reply", "suggested_post_parameters",
}


def safe_error(error, token=""):
    text = str(error)
    if token: text = text.replace(token, "[REDACTED]")
    return re.sub(r"(?<!\d)\d{5,}:[A-Za-z0-9_-]{10,}", "[REDACTED]", text)


class TokenFilter(logging.Filter):
    def filter(self, record):
        record.msg = safe_error(record.getMessage())
        record.args = ()
        return True


def normalize_payload(endpoint, data):
    if endpoint not in METHODS:
        raise ValueError(f"Unsupported Bale API method: {endpoint}")
    result = dict(data)
    # PTB 22 converts its reply_to_message_id convenience argument to the
    # Telegram-only ReplyParameters object before reaching this boundary.
    reply = result.get("reply_parameters")
    if reply is not None:
        reply_id = reply.get("message_id") if isinstance(reply, dict) else getattr(reply, "message_id", None)
        if reply_id is not None:
            result["reply_to_message_id"] = reply_id
    mode = result.get("parse_mode")
    for key in ("text", "caption"):
        if isinstance(result.get(key), str):
            result[key] = render_text(result[key], mode)
    for key in TELEGRAM_ONLY_FIELDS:
        result.pop(key, None)
    if endpoint == "getUpdates":
        result = {k: v for k, v in result.items() if k in {"offset", "limit", "timeout"}}
    if endpoint == "deleteWebhook":
        result = {}  # Bale does not document drop_pending_updates.
    return result


def request_pair():
    kwargs = dict(connection_pool_size=8, pool_timeout=10, connect_timeout=10,
                  read_timeout=40, write_timeout=20, httpx_kwargs={"trust_env": False})
    return HTTPXRequest(**kwargs), HTTPXRequest(**kwargs)


class BaleBot(ExtBot):
    def __init__(self, token, *, request=None, get_updates_request=None):
        super().__init__(token=token, base_url=API_URL, base_file_url=FILE_URL,
                         request=request, get_updates_request=get_updates_request)
        # httpx INFO logs include request URLs (and therefore bot tokens).
        # Add an idempotent redactor instead of enabling unsafe debug output.
        for logger in (logging.getLogger("httpx"), self._LOGGER):
            if not any(isinstance(f, TokenFilter) for f in logger.filters):
                logger.addFilter(TokenFilter())

    async def _do_post(self, endpoint, data, **kwargs):
        return await super()._do_post(endpoint, normalize_payload(endpoint, data), **kwargs)
