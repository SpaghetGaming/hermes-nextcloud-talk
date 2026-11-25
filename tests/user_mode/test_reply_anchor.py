"""Reply-anchor injection: a main-timeline reply hands over the quoted parent.

Talk embeds the whole parent message in every reply payload; before v1.20.0 the
adapter read only ``parent.id`` (for reactions to approvals) and dropped the
text, so "start the work you recommended" arrived with no anchor. No network:
``handle_message`` is the recording stub and HTTP goes through
``httpx.MockTransport`` (including the context-endpoint fallback).
"""

import asyncio

import httpx

from user.adapter import (
    REPLY_ANCHOR_MAX_CHARS,
    ROOM_TYPE_ONE_TO_ONE,
    NextcloudTalkUserAdapter,
    _reply_anchor_line,
    _with_reply_anchor,
)
from gateway.config import PlatformConfig

PARENT = {"id": 8885, "actorType": "users", "actorId": "hermes-agent",
          "actorDisplayName": "Hermes", "timestamp": 1795531092,
          "message": "Want me to drive the store installs, or will you click them?",
          "messageParameters": [], "messageType": "comment"}


def _run(coro):
    return asyncio.run(coro)


def _adapter(**extra) -> NextcloudTalkUserAdapter:
    adapter = NextcloudTalkUserAdapter(PlatformConfig(extra={
        "server_url": "https://cloud.example.com", "username": "hermes-bot",
        "app_password": "s3cr3t", **extra}))
    adapter._capabilities_checked = True
    return adapter


def _dm(adapter, token="dm1"):
    adapter._room_meta[token] = {"token": token, "type": ROOM_TYPE_ONE_TO_ONE,
                                 "displayName": "Spaghet"}


def _reply(msg_id, text, *, parent=None, thread=None):
    m = {"id": int(msg_id), "actorId": "spaghet", "actorType": "users",
         "actorDisplayName": "Spaghet", "message": text, "messageType": "comment",
         "messageParameters": {}, "timestamp": 1795531200, "threadId": int(msg_id)}
    if parent is not None:
        m["parent"] = parent
    if thread is not None:  # a real (titled) thread reply: the thread machinery's job
        m.update(isThread=True, threadId=int(thread), threadTitle="Taxes")
    return m


# -- pure helpers ---------------------------------------------------------------


def test_anchor_line_carries_author_text_id_and_time():
    line = _reply_anchor_line(PARENT)
    assert line.startswith("Hermes: Want me to drive the store installs")
    assert "id 8885" in line and "2026-11-24" in line


def test_anchor_line_resolves_placeholders_and_caps_length():
    parent = dict(PARENT, message="see {file} and {mention-u1} {object}",
                  messageParameters={"file": {"type": "file", "name": "plan.pdf",
                                              "mimetype": "application/pdf"},
                                     "mention-u1": {"type": "user", "id": "spaghet", "name": "spaghet"},
                                     "object": {"type": "talk-poll", "name": "Pick"}})
    line = _reply_anchor_line(parent)
    assert "plan.pdf" in line and "@spaghet" in line and "[poll: Pick]" in line
    assert "{" not in line  # no unresolved placeholders left
    long_parent = dict(PARENT, message="x" * (REPLY_ANCHOR_MAX_CHARS + 500))
    assert len(_reply_anchor_line(long_parent)) <= REPLY_ANCHOR_MAX_CHARS + 200


def test_anchor_line_empty_for_system_or_blank_parent():
    assert _reply_anchor_line({}) == ""
    assert _reply_anchor_line(dict(PARENT, systemMessage="message_edited")) == ""
    assert _reply_anchor_line(dict(PARENT, message="   ")) == ""


def test_with_reply_anchor_keeps_their_message_last():
    out = _with_reply_anchor("start the work you recommended", "Hermes: Want me to drive [id 8885]")
    assert out.index("Hermes: Want me to drive") < out.index("start the work")
    assert "earlier message" in out


# -- _on_message end-to-end -----------------------------------------------------


def test_main_timeline_reply_gets_the_quoted_parent_injected():
    adapter = _adapter()
    _dm(adapter)
    _run(adapter._on_message("dm1", _reply("2", "start the work you recommended",
                                           parent=PARENT)))
    assert len(adapter.handled_events) == 1
    text = adapter.handled_events[0].text
    assert "Hermes: Want me to drive the store installs" in text
    assert "start the work you recommended" in text
    assert text.index("Hermes: Want me to drive") < text.index("start the work")


def test_plain_message_and_thread_reply_get_no_anchor_block():
    adapter = _adapter()
    _dm(adapter)
    _run(adapter._on_message("dm1", _reply("1", "hello")))
    _run(adapter._on_message("dm1", _reply("2", "in-thread", thread="9")))
    assert "replying to this earlier message" not in adapter.handled_events[0].text
    assert "replying to this earlier message" not in adapter.handled_events[1].text


def test_parent_already_in_the_backlog_is_not_repeated():
    adapter = _adapter()
    _dm(adapter)
    # An unaddressed-looking message becomes backlog context, then a later
    # reply quoting it must not get the same text twice.
    _run(adapter._on_message("dm1", _reply("1", "the offer", parent=None)))
    adapter._remember("dm1", {"id": "hermes-bot", "display_name": "Hermes", "type": "users"},
                      "Want me to drive?", msg_id="8885")
    _run(adapter._on_message("dm1", _reply("2", "yes do it", parent=dict(
        PARENT, message="Want me to drive?"))))
    text = adapter.handled_events[-1].text
    assert text.count("Want me to drive?") == 1


def test_missing_parent_text_falls_back_to_the_context_endpoint():
    adapter = _adapter()
    _dm(adapter)

    def handler(request):
        assert request.url.path.endswith("/chat/dm1/8885/context")
        return httpx.Response(200, json={"ocs": {"data": [
            {"id": 8884, "actorDisplayName": "someone", "message": "noise",
             "messageType": "comment", "messageParameters": {}, "timestamp": 1795531000},
            dict(PARENT)]}})

    adapter._http_client = httpx.AsyncClient(base_url="https://cloud.example.com",
                                             transport=httpx.MockTransport(handler))
    bare = dict(PARENT, message="")  # a trimmed payload: no embedded text
    _run(adapter._on_message("dm1", _reply("2", "start it", parent=bare)))
    assert "Want me to drive the store installs" in adapter.handled_events[0].text


def test_context_fallback_failure_is_silent():
    adapter = _adapter()
    _dm(adapter)

    def handler(request):
        return httpx.Response(500, text="boom")

    adapter._http_client = httpx.AsyncClient(base_url="https://cloud.example.com",
                                             transport=httpx.MockTransport(handler))
    _run(adapter._on_message("dm1", _reply("2", "start it", parent=dict(PARENT, message=""))))
    text = adapter.handled_events[0].text
    assert text == "start it"  # no anchor, but the turn still goes through
