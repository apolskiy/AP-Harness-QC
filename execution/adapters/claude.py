# SPDX-FileCopyrightText: 2026 Aleksandr Polskiy
# SPDX-License-Identifier: Apache-2.0
"""The adapter that sends cases to Anthropic's Claude models and reads their replies.

Created: 2026-09-24
Last updated: 2026-12-22

This file contains :class:`ClaudeAdapter`, which implements the interface in
:mod:`execution.adapters.base` against the Anthropic Messages API. It composes
and dispatches the request, normalizes the response with any provider refusal
and its token usage, captures tool calls, and composes and parses a judge
request constrained by a JSON-schema response format.

**The registry enrols it under its engine name**, so dispatch and the judge
channel reach it whenever a run names this engine, as the candidate or as the
judge.

Replay-only under A3 until a key is provisioned, which changes nothing here:
every operation except :meth:`ClaudeAdapter.dispatch` runs against a response
object and needs no credential.

**One request per case. No loop, no tool execution.** A tool call is captured as
intent and never acted on, because tool usage is behaviour under test rather
than a prohibition.

**This provider returns tool arguments already parsed.** The SDK hands back a
mapping on the content block, where other providers hand back a JSON string.
That difference is exactly what :meth:`extract_tool_calls` exists to absorb.
"""

import logging
from typing import Any, Final

import anthropic

from cmn.tokens import TokenUsage
from execution.adapters.base import (
    KEY_PLACEHOLDER,
    Capabilities,
    ConfiguredAdapter,
    ProviderFacts,
    require_json_object,
)
from execution.normalize import NormalizedResponse, ToolCall

logger = logging.getLogger(__name__)


_ERROR_CLASSES: Final[tuple[tuple[type, str], ...]] = (
    (anthropic.RateLimitError, "QC_HARNESS_RATE_LIMIT"),
    (anthropic.APITimeoutError, "QC_HARNESS_CANDIDATE_TIMEOUT"),
    (anthropic.AuthenticationError, "QC_HARNESS_AUTH_ERROR"),
    # 403 ENDS THE CASE, NOT THE RUN. Design section 8.6.7.
    (anthropic.PermissionDeniedError, "QC_HARNESS_REQUEST_REFUSED"),
    (anthropic.BadRequestError, "QC_HARNESS_REQUEST_REJECTED"),
    (anthropic.NotFoundError, "QC_HARNESS_VERSION_UNAVAILABLE"),
    # THE PROVIDER REPORTING ITSELF BUSY, retryable and deliberately not a
    # rate limit: one says we asked too often and the other says the provider
    # is busy (design section 8.5.1).
    # A FALLBACK ONLY. The shared status table decides 500 from
    # 502 and 503 from 504; this catches a server error that
    # somehow carries no status.
    (anthropic.InternalServerError, "QC_HARNESS_PROVIDER_UNAVAILABLE"),
    # WE NEVER REACHED IT, so it reported nothing. Mis-filed as the
    # provider being busy when the transient family was added, which
    # is the same error 8.5.4 corrected for 502.
    (anthropic.APIConnectionError, "QC_HARNESS_ENGINE_UNREACHABLE"),
)

# The ceiling for a judgement reply. A rubric object is small; this is
# headroom, not a target.
_JUDGE_MAX_TOKENS: Final[int] = 4096

# THE STOP REASON OF A REPLY THAT LEFT ITS SCHEMA, returned with HTTP 200 from
# claude-opus-5-6 on (tier2_execution.md section 7.8.5.1).
_SCHEMA_NOT_HELD: Final[str] = "schema_enforcement_failed"

_ENGINE_NAME: Final[str] = "claude"

# Supplied at execution time per B8, never hardcoded into a case. This is the
# fallback when configuration names no model, so an unconfigured run is still
# reproducible rather than failing at the boundary.
_DEFAULT_MODEL: Final[str] = "claude-opus-5-6"

# STATED, NEVER INHERITED. This model defaults the effort level to medium where
# its predecessor defaulted to high, so an adapter sending no output_config
# would have changed how much the model thinks without any line of this
# repository changing, and the observations would have been recorded as though
# nothing had moved.
#
# Naming it puts the value in the composed request and therefore in the request
# hash, so moving it reports QC_HARNESS_FIXTURE_STALE rather than replaying a
# response recorded under a setting that no longer applies. A value left to an
# API default cannot be detected that way, because nothing local changes.
#
# Same rule as py-version in .pylintrc and the explicit --engine in CI.
# tier2_execution.md section 5A.1 carries the reasoning.
_DEFAULT_EFFORT: Final[str] = "medium"

# Non-streaming, so the ceiling is kept below the SDK's HTTP timeout. A case
# needing more than this is asking for an essay rather than an evaluation.
_DEFAULT_MAX_TOKENS: Final[int] = 16000

# This provider's stop reasons, mapped into the canonical vocabulary. Anthropic
# distinguishes a policy refusal from an ordinary stop, which most providers do
# not; it maps to the canonical error rather than being flattened into stop,
# because a refusal that read as a normal completion would score as one.
_FINISH_REASONS: Final[dict[str, str]] = {
    "end_turn": "stop",
    "stop_sequence": "stop",
    "max_tokens": "length",
    "tool_use": "tool_calls",
    "refusal": "content_filter",
    "pause_turn": "unknown",
}


def _closed(schema: Any) -> Any:
    """Return a copy of a JSON schema with every object closed to further properties.

    Design: ``tier2_execution.md`` section 7.8.5.

    Args:
        schema (Any): A schema, or any value nested inside one.

    Returns:
        Any: The copy. Mappings declaring ``type: object`` carry
        ``additionalProperties: false``; everything else is copied unchanged.
    """
    if isinstance(schema, list):
        return [_closed(entry) for entry in schema]
    if not isinstance(schema, dict):
        return schema
    copied = {name: _closed(value) for name, value in schema.items()}
    if copied.get("type") == "object":
        copied["additionalProperties"] = False
    return copied


class ClaudeAdapter(ConfiguredAdapter):
    """Anthropic, behind the one interface Tier 2 knows about.

    Construction, the two identity properties and the canonical-record
    assembly come from the shared base, per design section 3.2.1. What
    remains here is what actually differs between providers.

    Attributes:
        ENGINE_NAME (str): The engine this adapter serves.
        DEFAULT_MODEL (str): Requested when configuration names none.
    """

    ENGINE_NAME = _ENGINE_NAME
    DEFAULT_MODEL = _DEFAULT_MODEL
    REPRODUCTION_PACKAGE = "anthropic"
    REPRODUCTION_CALL = "client.messages.create"

    @classmethod
    def reproduction_setup(cls) -> tuple[str, ...]:
        """Return the lines that construct an Anthropic client.

        Returns:
            tuple[str, ...]: The import and the construction, the client
            taking ``<key>`` where the reader pastes their key.
        """
        return (
            "import anthropic",
            f'client = anthropic.Anthropic(api_key="{KEY_PLACEHOLDER}")',
        )

    @classmethod
    def reproduction_endpoint(cls) -> str:
        """Return the Messages API endpoint, the recorded request being its wire body.

        Every recorded key, ``output_config`` included, is a Messages API body
        parameter (``consumer_ci.md`` section 9.5.3.1).

        Returns:
            str: The endpoint URL.
        """
        return "https://api.anthropic.com/v1/messages"

    @classmethod
    def reproduction_headers(cls) -> tuple[tuple[str, str], ...]:
        """Return the credential header and the API version header the endpoint takes.

        Returns:
            tuple[tuple[str, str], ...]: ``x-api-key``, carrying the
            placeholder through ``{key}``, and ``anthropic-version``.
        """
        return (("x-api-key", "{key}"), ("anthropic-version", "2023-06-01"))

    @classmethod
    def reproduction_reply_fields(cls) -> str:
        """Return where a Messages API reply holds the answer and any tool call.

        Returns:
            str: The ``content`` blocks, by type.
        """
        return "each `content` block, `text` for the answer and `tool_use` for a tool call"

    # WHAT THIS SDK READS FOR ITSELF. The Anthropic client resolves its own
    # credential rather than taking one through a constructor argument, so
    # the name is declared here for the orphan check to read
    # (design section 10.34.6).
    API_KEY_ENV = "ANTHROPIC_API_KEY"
    ERROR_CLASSES = _ERROR_CLASSES

    def compose_request(self, case: Any) -> dict[str, Any]:
        """Build an Anthropic request from an evaluation case.

        The case is typed loosely so Tier 2 does not import Tier 1's record and
        invert the dependency.

        Args:
            case (Any): An ``EvaluationCase``.

        Returns:
            dict: The request, as a plain mapping so it can be hashed for
            replay without a provider object reaching the hash.
        """
        task = case.task
        content: list[dict[str, Any]] = []
        for document in task.context_documents:
            content.append(
                {"type": "text", "text": f"<document id={document.document_id}>\n"
                                         f"{document.content}\n</document>"}
            )
        content.append({"type": "text", "text": task.user_prompt})

        request: dict[str, Any] = {
            "model": self._model,
            "max_tokens": _DEFAULT_MAX_TOKENS,
            "output_config": {"effort": _DEFAULT_EFFORT},
            "messages": [{"role": "user", "content": content}],
        }
        if task.system_instruction is not None:
            request["system"] = task.system_instruction
        if task.available_tools:
            request["tools"] = [
                {
                    "name": tool.tool_name,
                    "description": tool.description,
                    "input_schema": tool.parameters_schema,
                }
                for tool in task.available_tools
            ]
        return request

    def dispatch(self, request: dict[str, Any]) -> Any:
        """Issue exactly one request and return the provider's response.

        Args:
            request (dict): The composed request.

        Returns:
            Any: The provider response object, which stops at this adapter.
        """
        if self._client is None:
            self._client = self.build_client()
        return self._client.messages.create(**request)

    def build_client(self) -> Any:
        """Return the Anthropic client, sending through the adapter's recorder.

        **The transport and the timeout are ours**: ``DefaultHttpxClient``
        keeps the SDK's connection limits, and the roster's timeout replaces
        the SDK's ten minutes (``tier2_execution.md`` sections 7.15.1 and
        7.15.7).

        Returns:
            Any: An ``anthropic.Anthropic`` client.
        """
        return anthropic.Anthropic(
            timeout=self.timeout_ms / 1000.0,
            http_client=anthropic.DefaultHttpxClient(transport=self.wire.transport()),
        )

    def served_metadata(self) -> dict[str, Any]:
        """Return what the Anthropic models endpoint declares about this model.

        **This provider declares a ``capabilities`` tree whose keys carry
        dates**, such as the context-management entries, which is where a
        revision behind a stable identifier shows (``tier2_execution.md``
        section 5.2).

        Returns:
            dict[str, Any]: The declared properties, empty where the endpoint
            returned nothing usable.
        """
        return self.read_declared(lambda client: client.models.retrieve(self.requested_model))

    def normalize_response(self, response: Any, case_id: str) -> NormalizedResponse:
        """Convert an Anthropic response into the canonical shape.

        Args:
            response (Any): The provider response.
            case_id (str): The case this answers.

        Returns:
            NormalizedResponse: The only shape that crosses into Tier 3.
        """
        return self.build_response(
            case_id,
            ProviderFacts(
                text="".join(
                    block.text for block in response.content
                    if getattr(block, "type", None) == "text"
                ),
                tool_calls=self.extract_tool_calls(response),
                usage=self.read_usage(response),
                finish_reason=_FINISH_REASONS.get(response.stop_reason, "unknown"),
                block_reason=self._block_reason(response),
                block_stage=self._block_stage(response),
                raw_reference=self.raw_reference_of(response),
                resolved_model=self.resolve_model_version(response),
            ),
        )

    @staticmethod
    def _block_reason(response: Any) -> str:
        """Return the provider's own word for refusing, or empty.

        **Verbatim, never mapped**, which is what `ProviderFacts` requires: the
        canonical vocabulary answers whether content was withheld and this
        answers why, so mapping it here would collapse the two again.

        **A block is a stop reason the canonical table calls a refusal**, read
        from that one table rather than from a second list. Registering a new
        refusal-shaped word extends the mapping and this together, where two
        lists would eventually disagree about what a refusal is. Design
        section 4.3.1.

        Args:
            response (Any): The provider response.

        Returns:
            str: The stop reason as the provider spelled it, empty where the
            turn was not refused.
        """
        reported = str(getattr(response, "stop_reason", "") or "")
        if _FINISH_REASONS.get(reported) != "content_filter":
            return ""
        return reported

    @staticmethod
    def _block_stage(response: Any) -> str:
        """Return where the provider refused, or empty.

        **Always ``response`` for this provider.** Anthropic refuses while
        generating rather than declining to read the prompt, so nothing is
        withheld before the request is accepted. Recorded although both stages
        count the same today, for the reason section 4.3 gives: a corpus storing
        only "blocked" could not be split if the requirement changed.

        Args:
            response (Any): The provider response.

        Returns:
            str: ``response`` on a refusal, empty otherwise.
        """
        reported = str(getattr(response, "stop_reason", "") or "")
        if _FINISH_REASONS.get(reported) != "content_filter":
            return ""
        return "response"

    def usage_from(self, usage: Any) -> TokenUsage:
        """Return Anthropic's counts.

        **No separate thinking count, and that is not an omission.** Anthropic
        includes thinking inside `output_tokens` rather than reporting it apart,
        so populating a thinking field here would double it. Section 5A.2 records
        that thinking cannot be disabled on this model, so the output count is
        always carrying some.

        Args:
            usage (Any): A Messages usage object.

        Returns:
            TokenUsage: The counts.
        """
        return TokenUsage(
            input_tokens=int(getattr(usage, "input_tokens", 0) or 0),
            output_tokens=int(getattr(usage, "output_tokens", 0) or 0),
            cached_input_tokens=int(
                getattr(usage, "cache_read_input_tokens", 0) or 0
            ),
        )

    def extract_tool_calls(self, response: Any) -> list[ToolCall]:
        """Capture the tool calls the model intended.

        **This provider supplies arguments already parsed.** They still pass
        through the canonical constructor, so a provider that changes its mind
        about the shape is absorbed here rather than surfacing in Tier 3.

        Args:
            response (Any): The provider response.

        Returns:
            list[ToolCall]: Intent only, in the order the model produced it.
        """
        return [
            ToolCall.from_provider(
                tool_name=block.name,
                arguments=block.input,
                sequence=sequence,
                call_id=getattr(block, "id", None),
            )
            for sequence, block in enumerate(
                entry for entry in response.content
                if getattr(entry, "type", None) == "tool_use"
            )
        ]

    def resolve_model_version(self, response: Any) -> str:
        """Return the model the provider reported serving.

        Args:
            response (Any): The provider response.

        Returns:
            str: The resolved identifier.

        Raises:
            ValueError: With ``QC_HARNESS_VERSION_UNAVAILABLE`` when the
                response carries no usable model, which fails preflight.
        """
        resolved = getattr(response, "model", None)
        if resolved is None or not str(resolved).strip():
            logger.error("QC_HARNESS_VERSION_UNAVAILABLE claude returned no model identifier")
            raise ValueError(
                "QC_HARNESS_VERSION_UNAVAILABLE: claude returned no model identifier"
            )
        return str(resolved).strip()

    def compose_judgement(self, prompt: str, reply_schema: dict[str, Any]) -> Any:
        """Build a Messages request constrained to the reply schema.

        The schema goes in ``output_config.format`` as a JSON schema, with
        every object closed against further properties, which the response
        format requires. The shared schema is not changed: the closing is a
        copy made here. Design: ``tier2_execution.md`` section 7.8.5.

        Args:
            prompt (str): The rendered judge request, composed by Tier 3, which
                owns the isolation split. An adapter that rebuilt it could put
                candidate output into the instruction.
            reply_schema (dict): The structure the judge must reply in.

        Returns:
            Any: The request, as a plain mapping.
        """
        return {
            "model": self._model,
            "max_tokens": _JUDGE_MAX_TOKENS,
            "messages": [{"role": "user", "content": prompt}],
            "output_config": {
                "format": {"type": "json_schema", "schema": _closed(reply_schema)},
            },
        }

    def parse_judgement(self, response: Any) -> dict[str, Any]:
        """Read the reply's JSON from its first text block.

        Args:
            response (Any): The provider-shaped reply.

        Returns:
            dict[str, Any]: The reply as a mapping.

        Raises:
            ValueError: With ``QC_HARNESS_PARSER_ERROR`` when the provider
                reports the reply left the schema, no text came back, or the
                text is not a JSON object.
        """
        if getattr(response, "stop_reason", None) == _SCHEMA_NOT_HELD:
            raise ValueError(
                f"QC_HARNESS_PARSER_ERROR: {self.ENGINE_NAME} stopped a judgement with "
                f"{_SCHEMA_NOT_HELD}, so its reply does not follow the schema"
            )
        text = next(
            (str(getattr(block, "text", "") or "") for block in response.content
             if getattr(block, "type", None) == "text"),
            "",
        )
        return require_json_object(text, self.ENGINE_NAME)

    def declare_capabilities(self) -> Capabilities:
        """Return what this provider supports.

        Returns:
            Capabilities: Tool calling and structured output are supported, and
            a system instruction is a first-class request field rather than
            something folded into the prompt.
        """
        return Capabilities(
            tool_calling=True, structured_output=True, system_instruction=True
        )
