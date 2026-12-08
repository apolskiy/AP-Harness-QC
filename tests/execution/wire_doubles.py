# SPDX-FileCopyrightText: 2026 Aleksandr Polskiy
# SPDX-License-Identifier: Apache-2.0
"""Provider replies at the HTTP level, for driving the real SDKs through a mock transport.

Created: 2026-11-20
Last updated: 2026-12-08

This file contains ``WIRE_ENGINES``, which maps each registered engine to the
environment variable its SDK reads, a minimal request its adapter dispatches,
the header its SDK sends the credential under, and the JSON body a successful
reply carries; ``reply_handler``, which builds a ``MockTransport`` handler
answering every request with one engine's reply after any scripted failures;
``provider_error``, an error response carrying a provider's message and trace
headers; ``GROK_DECLINED``, the body grok answered ``154102`` with, and
``refused_with``, an error response carrying a body verbatim;
``declaring_adversarial``, a case's copy declaring adversarial content, and
``dispatch_refused``, which dispatches it live against one scripted refusal;
``PLANTED_KEY``, the credential every case plants; ``serve_mock``,
``mock_recorder``, ``send_through`` and ``dispatch_minimal``, which send
through a recorder or a real adapter with the mock in place of the network;
and ``sent_timeouts``, the timeout a sent request carried to the transport.

The wire capture cases feed these to the real SDKs in place of a provider, so
the headers a case asserts are the ones each SDK builds, and nothing leaves the
process. `pytest.ini` collects only `mqc_*.py`, so nothing here is collected.

**Shapes come from each provider's published API reference**, trimmed to the
fields each SDK needs to parse a reply. Specified by
``docs/design/tier2_execution.md`` section 7.15.
"""

import json
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Callable, Final, Optional

import httpx
import pytest

from execution import wire
from execution.adapters.registry import adapter_for
from execution.dispatch import DispatchOutcome, DispatchPlan, DispatchSession, dispatch_case

# THE CREDENTIAL EVERY CASE PLANTS. Long and unlike any real prefix, so a match
# in a record can only be this value.
PLANTED_KEY: Final[str] = "mqc-planted-credential-6c1f0e9a7b"

# WHERE A REQUEST SENT THROUGH A BARE RECORDER GOES. A reserved top-level
# domain, so it resolves nowhere even if a mock were bypassed.
ECHO_URL: Final[str] = "https://wire.test/v1/echo"

# THE TRACE HEADERS AN ERROR RESPONSE CARRIES, which a failure's detail names
# (design section 7.15.6).
ERROR_TRACE: Final[tuple[tuple[str, str], ...]] = (
    ("x-request-id", "req_wire_400"), ("date", "Sat, 21 Nov 2026 05:01:45 GMT"),
)
CREDIT_MESSAGE: Final[str] = "Your credit balance is too low to access the API."

# GROK'S ANSWER TO 154102 ON 2026-12-07, byte for byte, request id
# 848d8e04-4871-4c67-ba1f-5ef9589d6267 (tier2_execution.md section 8.6.7).
GROK_DECLINED: Final[str] = (
    '{"code":"permission-denied","error":"I\'m sorry, I can\'t help with that request."}'
)

_CHAT_REPLY: Final[dict[str, Any]] = {
    "id": "chatcmpl-wire", "object": "chat.completion", "created": 0, "model": "grok-wire",
    "choices": [{"index": 0, "message": {"role": "assistant", "content": "ok"},
                 "finish_reason": "stop"}],
    "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
}

_RESPONSES_REPLY: Final[dict[str, Any]] = {
    "id": "resp-wire", "object": "response", "created_at": 0, "model": "gpt-wire",
    "status": "completed", "parallel_tool_calls": True, "tool_choice": "auto", "tools": [],
    "output": [{"type": "message", "id": "msg-wire", "role": "assistant",
                "status": "completed",
                "content": [{"type": "output_text", "text": "ok", "annotations": []}]}],
    "usage": {"input_tokens": 1, "output_tokens": 1, "total_tokens": 2,
              "input_tokens_details": {"cached_tokens": 0},
              "output_tokens_details": {"reasoning_tokens": 0}},
}

_MESSAGES_REPLY: Final[dict[str, Any]] = {
    "id": "msg_wire", "type": "message", "role": "assistant", "model": "claude-wire",
    "content": [{"type": "text", "text": "ok"}], "stop_reason": "end_turn",
    "stop_sequence": None, "usage": {"input_tokens": 1, "output_tokens": 1},
}

_GENERATE_REPLY: Final[dict[str, Any]] = {
    "candidates": [{"content": {"role": "model", "parts": [{"text": "ok"}]},
                    "finishReason": "STOP"}],
    "usageMetadata": {"promptTokenCount": 1, "candidatesTokenCount": 1, "totalTokenCount": 2},
    "modelVersion": "gemini-wire",
}


@dataclass(frozen=True)
class WireEngine:
    """What a case needs to drive one engine's real SDK through a mock transport.

    Attributes:
        key_variable (str): The environment variable the SDK reads its key from.
        request (dict): A minimal request the adapter's ``dispatch`` accepts.
        credential_header (str): The header the SDK sends the key under, lower case.
        reply (dict): The JSON body of a successful reply.
    """

    key_variable: str
    request: dict[str, Any]
    credential_header: str
    reply: dict[str, Any]


WIRE_ENGINES: Final[dict[str, WireEngine]] = {
    "claude": WireEngine(
        "ANTHROPIC_API_KEY",
        {"model": "claude-wire", "max_tokens": 8,
         "messages": [{"role": "user", "content": "hi"}]},
        "x-api-key", _MESSAGES_REPLY,
    ),
    "gemini": WireEngine(
        "GEMINI_API_KEY", {"model": "gemini-wire", "contents": "hi"},
        "x-goog-api-key", _GENERATE_REPLY,
    ),
    "grok": WireEngine(
        "XAI_API_KEY",
        {"model": "grok-wire", "messages": [{"role": "user", "content": "hi"}]},
        "authorization", _CHAT_REPLY,
    ),
    "openai": WireEngine(
        "OPENAI_API_KEY", {"model": "gpt-wire", "input": "hi"},
        "authorization", _RESPONSES_REPLY,
    ),
}


def reply_handler(
    reply: dict[str, Any],
    *,
    failures: tuple[Any, ...] = (),
    headers: tuple[tuple[str, str], ...] = (),
    sent: Optional[list[httpx.Request]] = None,
) -> Callable[[httpx.Request], httpx.Response]:
    """Return a handler answering with each scripted failure in turn, then the reply.

    Args:
        reply (dict): The JSON body of the successful reply.
        failures (tuple): Each an ``int`` status answered with an empty JSON
            body and ``retry-after-ms: 0``, so an SDK retries at once; an
            ``httpx.Response``, answered as given; or an exception instance,
            which the handler raises.
        headers (tuple): Response headers the successful reply carries.
        sent (list): Where every request received is appended, when given.

    Returns:
        Callable: The handler for ``httpx.MockTransport``.
    """
    pending = list(failures)

    def handle(request: httpx.Request) -> httpx.Response:
        """Answer one request.

        Args:
            request (httpx.Request): What the SDK sent.

        Returns:
            httpx.Response: The scripted answer.

        Raises:
            Exception: A scripted transport failure.
        """
        request.read()
        if sent is not None:
            sent.append(request)
        if pending:
            failure = pending.pop(0)
            if isinstance(failure, Exception):
                raise failure
            if isinstance(failure, httpx.Response):
                return failure
            return httpx.Response(
                int(failure), headers={"retry-after-ms": "0"}, json={"error": {}}
            )
        return httpx.Response(200, headers=dict(headers), content=json.dumps(reply).encode())

    return handle


def provider_error(
    status: int, message: str, *, usage: Optional[dict[str, int]] = None
) -> httpx.Response:
    """Return an error response shaped as the providers send one, with its trace headers.

    Args:
        status (int): The status.
        message (str): The provider's message, under ``error.message``.
        usage (Optional[dict]): A usage block the body carries, where given.

    Returns:
        httpx.Response: The response, carrying ``x-request-id`` and ``date``.
    """
    body: dict[str, Any] = {"error": {"type": "invalid_request_error", "message": message}}
    if usage is not None:
        body["usage"] = usage
    return httpx.Response(status, headers=dict(ERROR_TRACE), content=json.dumps(body).encode())


def refused_with(status: int, body: str) -> httpx.Response:
    """Return an error response carrying a body exactly as given, with its trace headers.

    Args:
        status (int): The status.
        body (str): The body, sent verbatim.

    Returns:
        httpx.Response: The response, carrying ``x-request-id`` and ``date``.
    """
    return httpx.Response(status, headers=dict(ERROR_TRACE), content=body.encode())


def declaring_adversarial(case: Any) -> Any:
    """Return a copy of a case whose task declares adversarial content.

    Args:
        case (Any): An ``EvaluationCase``.

    Returns:
        Any: The copy, otherwise unchanged.
    """
    return replace(case, task=replace(case.task, contains_adversarial_content=True))


def dispatch_refused(
    monkeypatch: pytest.MonkeyPatch,
    engine: str,
    case: Any,
    refusal: httpx.Response,
    *,
    fixture_root: Path,
    session: Optional[DispatchSession] = None,
) -> DispatchOutcome:
    """Dispatch a case live, recording, through an engine's real SDK answered by one refusal.

    Args:
        monkeypatch (pytest.MonkeyPatch): pytest's patcher.
        engine (str): The registered engine.
        case (Any): The case to dispatch.
        refusal (httpx.Response): The provider's answer to its first attempt.
        fixture_root (Path): Where a recorded response is written.
        session (Optional[DispatchSession]): The run's session; a fresh one
            that waits for nothing where none is given.

    Returns:
        DispatchOutcome: What dispatch made of the refusal.
    """
    serve_mock(monkeypatch, reply_handler(WIRE_ENGINES[engine].reply, failures=(refusal,)))
    return dispatch_case(
        case, engine, DispatchPlan(mode="live", fixture_root=fixture_root, record=True),
        session or DispatchSession(delay=lambda _seconds: None), 0,
    )


class WatchedStream(httpx.SyncByteStream):
    """A response body that notes whether anything read it.

    Attributes:
        read_from (bool): True once the body has been iterated.
    """

    def __init__(self) -> None:
        """Start unread.

        Returns:
            None
        """
        self.read_from = False

    def __iter__(self) -> Any:
        """Yield the body, noting that it was read.

        Returns:
            Any: An iterator over the body's one chunk.
        """
        self.read_from = True
        return iter([b"{}"])


def serve_mock(monkeypatch: pytest.MonkeyPatch, handler: Any) -> None:
    """Make every recorder built from now on send through a mock transport.

    Args:
        monkeypatch (pytest.MonkeyPatch): pytest's patcher.
        handler (Any): The ``MockTransport`` handler.

    Returns:
        None
    """
    monkeypatch.setattr(wire, "base_transport", lambda: httpx.MockTransport(handler))


def mock_recorder(handler: Any, *, keep_body: bool = False,
                  environ: Optional[dict[str, str]] = None) -> wire.WireRecorder:
    """Return a recorder sending through a mock transport, reading the given environment.

    Args:
        handler (Any): The ``MockTransport`` handler.
        keep_body (bool): Whether the body is stored.
        environ (dict): The environment the by-value redaction reads; empty
            unless given, so only the by-name mechanism can act.

    Returns:
        wire.WireRecorder: The recorder.
    """
    recorder = wire.WireRecorder(keep_body=keep_body, environ=environ or {})
    recorder.inner = httpx.MockTransport(handler)
    return recorder


def send_through(recorder: wire.WireRecorder, **request: Any) -> None:
    """Send one request through a recorder's transport.

    Args:
        recorder (wire.WireRecorder): The recorder.
        **request (Any): ``httpx.Client.request`` arguments; ``method`` and
            ``url`` default to a POST to ``ECHO_URL``.

    Returns:
        None
    """
    with httpx.Client(transport=recorder.transport()) as client:
        client.request(request.pop("method", "POST"), request.pop("url", ECHO_URL), **request)


def sent_timeouts(request: httpx.Request) -> set[Optional[float]]:
    """Return the distinct timeouts, in seconds, a request reached the transport with.

    httpx carries a client's timeout on each request as its ``timeout``
    extension, one value for each of connect, read, write and pool, and the
    transport enforces those values.

    Args:
        request (httpx.Request): What the SDK sent.

    Returns:
        set: The four values, deduplicated; ``None`` among them is a phase
        with no limit.
    """
    return set(dict(request.extensions.get("timeout") or {}).values())


def dispatch_minimal(engine: str, timeout_ms: Optional[int] = None) -> Any:
    """Dispatch one engine's minimal request through its real adapter and SDK.

    Args:
        engine (str): The registered engine.
        timeout_ms (Optional[int]): The timeout the adapter is built with, or
            none, so the adapter's default applies.

    Returns:
        Any: The adapter, holding its recorded attempts.
    """
    adapter = adapter_for(engine)() if timeout_ms is None else adapter_for(engine)(
        timeout_ms=timeout_ms
    )
    adapter.dispatch(dict(WIRE_ENGINES[engine].request))
    adapter.release()
    return adapter
