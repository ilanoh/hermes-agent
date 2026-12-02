"""WhatsApp group voice notes: the groups that send every voice note to speech to text, in one pass.

``voice_mention_patterns`` takes ``true`` (every admitted group), ``false`` (the default) or a list of
group JIDs. In such a group a captionless voice note is transcribed once, before the mention gate: a
transcript matching ``mention_patterns`` addresses the bot like a typed mention (#102330), and the
transcript of one that does not is what observe mode keeps as context. In any other group a voice
note reaches STT only once the bot is addressed. A DM transcribes through its turn, as always.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from typing import Any, Optional

from gateway.platforms.event import MessageType
from gateway.platforms.helpers import discard_clips, transcribe_group_clips, voice_mention_gate_enabled

logger = logging.getLogger(__name__)


def transcribes_group(adapter: Any, chat_id: str) -> bool:
    """Every voice note of *chat_id* goes to STT: ``voice_mention_patterns`` names it, or is true."""
    configured = (adapter.config.extra or {}).get("voice_mention_patterns")
    if isinstance(configured, (list, tuple, set, frozenset)):
        return chat_id in {str(entry).strip() for entry in configured}
    return voice_mention_gate_enabled(adapter.config.extra)


def is_captionless_voice(data: dict[str, Any]) -> bool:
    body = str(data.get("body") or "").strip().lower()
    return str(data.get("mediaType") or "") == "ptt" and body in ("", "[ptt received]")


@dataclass(frozen=True)
class HeardVoice:
    """What the gate heard in an unaddressed group message.

    ``spoken``: a transcript matched ``mention_patterns``, and ``paths`` are the clips the turn
    attaches. ``notes``: one note per clip once transcribed, else ``None``.
    """

    paths: tuple[str, ...] = ()
    notes: Optional[tuple[str, ...]] = None
    spoken: bool = False
    keep: frozenset = frozenset()

    def discard(self) -> None:
        """Delete the clips once nothing holds them, never the ones the bridge still references."""
        discard_clips(list(self.paths), self.keep)


async def hear_group_voice(adapter: Any, data: dict[str, Any]) -> HeardVoice:
    """Transcribe an unaddressed captionless voice note of a group that transcribes every voice note."""
    chat_id = str(data.get("chatId") or "")
    if (not is_captionless_voice(data) or not transcribes_group(adapter, chat_id)
            or not adapter._should_process_message(data, spoken_mention=True)):
        return HeardVoice()
    paths, _types = await adapter._collect_bridge_media(data, MessageType.VOICE)
    paths = tuple(p for p in paths if isinstance(p, str) and os.path.isabs(p))
    # A bridge-cached path stays referenced by the bridge's quotedMediaCache: never delete it.
    keep = frozenset(u for u in data.get("mediaUrls") or () if isinstance(u, str) and os.path.isabs(u))
    source = adapter.build_source(
        chat_id=chat_id, chat_name=data.get("chatName"), chat_type="group", user_id=data.get("senderId"),
        user_name=data.get("senderName"), message_id=data.get("messageId"))
    try:
        heard = await transcribe_group_clips(
            list(paths), adapter=adapter, source=source, patterns=adapter._mention_patterns or ())
    except Exception as exc:  # health: allow BLE001 -- an unroutable source is dropped by ingress anyway
        logger.warning("[%s] Group voice note could not enter the routed profile: %s", adapter.name, exc)
        return HeardVoice(paths=paths, keep=keep)
    return HeardVoice(paths=paths, notes=tuple(heard.notes), spoken=heard.spoken, keep=keep)
