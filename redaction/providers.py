"""Provider adapters for the LLM layers — one structured call, any backend.

Each provider takes a system prompt, a request, and a pydantic schema, and
returns the parsed answer (or ``None`` when the model produced nothing
usable), accumulating token usage as it goes. Failures the pipeline cannot
work around — missing credentials, API errors — are raised as
``ProviderError``.

Local models come through the OpenAI adapter for free: every common local
server (Ollama, llama.cpp, vLLM, LM Studio) speaks the OpenAI wire
protocol, so ``--provider openai --base-url http://localhost:11434/v1``
glosses with whatever the laptop is serving.
"""

import base64
import os
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Literal, Protocol, TypeVar

import anthropic
import httpx
import openai
from anthropic.types import ImageBlockParam, MessageParam, TextBlockParam
from openai.types.chat import ChatCompletionContentPartParam
from pydantic import BaseModel, ValidationError


class Piece(BaseModel):
    manner: Literal["body", "digression"]
    text: str


class WovenParagraph(BaseModel):
    pieces: list[Piece]


class ProviderError(Exception):
    """The provider cannot proceed: credentials, connectivity, or the API itself."""


MediaType = Literal["image/jpeg", "image/png", "image/gif", "image/webp"]
Schema = TypeVar("Schema", bound=BaseModel)

# The most one call may write, thinking included, and so the most it can cost.
MAX_OUTPUT_TOKENS = 24000


@dataclass(frozen=True)
class Call:
    """One request to a paid API, for the log in ``ledger.py``.

    ``outcome`` is "answered"; "unusable" for an answer that was billed but
    couldn't be read; or the error, which normally costs nothing.
    """

    task: str  # the name of the schema asked for
    label: str
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    cache_creation_input_tokens: int = 0
    cache_read_input_tokens: int = 0
    outcome: str = "answered"
    request_id: str | None = None
    organization: str | None = None


@dataclass(frozen=True)
class Picture:
    """An image to go with a request, which refers to it by ``name``."""

    name: str
    media_type: MediaType
    data: bytes

    @property
    def encoded(self) -> str:
        return base64.standard_b64encode(self.data).decode()


class Provider(Protocol):
    """Adapter interface — one implementation per API dialect.

    ``ask`` makes one structured call: system prompt, request, and the
    pydantic schema the answer must parse into (``None`` when the model
    produced nothing usable). Any redactional layer can bring its own
    schema — the glossator asks for woven paragraphs, the interpreter of
    tongues for language switches. ``context`` is a byte-stable prefix
    (synopsis + chapter) placed under a cache breakpoint: sequential calls
    sharing it pay ~0.1x for the cached span on Anthropic, and prefix
    reuse comes free on OpenAI and local servers. ``images`` are shown
    before the request, each under its name.
    """

    label: str
    model_id: str
    input_tokens: int
    output_tokens: int

    def ask(
        self,
        system: str,
        request: str,
        schema: type[Schema],
        context: str | None = None,
        images: Sequence[Picture] = (),
    ) -> Schema | None: ...


def _system_blocks(system: str, context: str | None) -> str | list[TextBlockParam]:
    """The system prompt, with ``context`` appended as a cached block when given.

    Shared by ``ask`` and ``count_input_tokens`` so the free count is built
    from exactly the request a real call sends.
    """
    if context is None:
        return system
    return [
        {"type": "text", "text": system},
        {"type": "text", "text": context, "cache_control": {"type": "ephemeral"}},
    ]


def _messages(request: str, images: Sequence[Picture]) -> list[MessageParam]:
    """The one user message, shared with ``count_input_tokens`` like the system prompt."""
    if not images:
        return [{"role": "user", "content": request}]
    blocks: list[TextBlockParam | ImageBlockParam] = []
    for image in images:
        blocks.append({"type": "text", "text": f"Picture {image.name}:"})
        blocks.append(
            {
                "type": "image",
                "source": {
                    "type": "base64",
                    "media_type": image.media_type,
                    "data": image.encoded,
                },
            }
        )
    blocks.append({"type": "text", "text": request})
    return [{"role": "user", "content": blocks}]


_FAMILY = re.compile(r"^(claude-[a-z]+)-\d")
_VERSIONED = re.compile(r"\b(claude-[a-z]+)-\d[\w-]*")
_DATED = re.compile(r"-\d{8}$")


def model_family(model: str) -> str:
    """``claude-opus-5-5`` → ``claude-opus``; anything unversioned is returned as-is."""
    match = _FAMILY.match(model)
    return match.group(1) if match else model


def family_label(label: str) -> str:
    """A provider label with the model version dropped: ``anthropic/claude-opus``.

    What caches and usage history key on, so a new release of the same
    family reuses everything an earlier one produced rather than orphaning
    it. Labels with no Claude model in them (OpenAI, local servers) pass
    through unchanged.
    """
    return _VERSIONED.sub(r"\1", label)


def model_name(label: str) -> str:
    """A label as a person would write it: ``anthropic/claude-opus-5-6`` → "Claude
    Opus 5.6". A model that isn't Claude keeps its own spelling."""
    model = label.split("/", 1)[-1]
    if not model.startswith("claude-"):
        return model
    words = [word for word in model.split("-") if not re.fullmatch(r"\d{6,}", word)]  # dates
    name = " ".join(word.capitalize() for word in words if not word.isdigit())
    return f"{name} {'.'.join(word for word in words if word.isdigit())}".strip()


class AnthropicProvider:
    """``model`` may be a bare family (``claude-opus``), resolved to the newest
    version the account lists — so the default follows new releases without
    an edit here — or an exact ID, used as given.
    """

    def __init__(self, model: str, base_url: str | None = None, effort: str | None = None) -> None:
        # The SDK's own default (2) retries 429/5xx with backoff but wasn't
        # enough to ride out a real run of transient 500s this session — a
        # long book means dozens of sequential calls, so raising it here
        # costs nothing on the common case and saves a manual re-run on a bad
        # patch of Anthropic's infra.
        self._client = anthropic.Anthropic(
            max_retries=6, **({"base_url": base_url} if base_url else {})
        )
        family = model_family(model)
        try:
            listed = [
                m for m in self._client.models.list(limit=100) if model_family(m.id) == family
            ]
        except anthropic.AnthropicError as error:
            if model == family:
                raise ProviderError(
                    f"can't resolve {family} to a version: {error}. If this is about "
                    "credentials, run `ant auth login` or set ANTHROPIC_API_KEY"
                ) from error
            listed = []  # an exact ID needs no listing; only cache migration loses out
        listed.sort(key=lambda m: m.created_at, reverse=True)
        if model == family:
            if not listed:
                raise ProviderError(f"no {family} model is available to this account")
            model = listed[0].id
        # Every spelling an earlier run of this family may have keyed a cache
        # under: each listed ID, its undated alias, and the model in use.
        versions = {model} | {m.id for m in listed} | {_DATED.sub("", m.id) for m in listed}
        suffix = f"+effort={effort}" if effort else ""
        self._versioned_labels = sorted(f"anthropic/{v}{suffix}" for v in versions)
        self.label = f"anthropic/{model}{suffix}"
        self.model = self.model_id = model
        self.input_tokens = 0
        self.output_tokens = 0
        # Separate from input_tokens: Anthropic's own usage object reports
        # cache writes/reads as distinct fields, billed at different
        # multipliers (~1.25x / ~0.1x of base input price) — folding them
        # into input_tokens would misprice any real-cost report built from
        # these counters. See redaction/estimate.py's own cache-write/read
        # modeling for the forward-looking (pre-call) counterpart of this.
        self.cache_creation_input_tokens = 0
        self.cache_read_input_tokens = 0
        # A call whose response truncates mid-JSON (see the ValidationError
        # catch in ask()) is still billed by Anthropic in full, but its usage
        # never reaches input_tokens/output_tokens above — there is nothing
        # to add, since the SDK's own Message parsing happens inside the
        # closure that raises. Counted here instead so a persisted usage
        # record (redaction/usage.py) can disclose the gap rather than
        # silently under-reporting real spend.
        self.truncated = 0
        self.on_call: Callable[[Call], None] = lambda call: None
        self._model = model
        self._effort = effort
        # Optimistic until proven otherwise: adaptive thinking isn't available
        # on every model (Haiku 4.5 rejects it outright with a 400), and which
        # models support it isn't something to hardcode a list for — it's
        # cheaper and more robust to just find out from the API once per
        # instance and stop asking, than to guess from a model name.
        self._thinking = True

    def versioned_labels(self) -> list[str]:
        """Version-specific labels for this family, for migrating old cache keys."""
        return self._versioned_labels

    def ask(
        self,
        system: str,
        request: str,
        schema: type[Schema],
        context: str | None = None,
        images: Sequence[Picture] = (),
    ) -> Schema | None:
        extra = {"output_config": {"effort": self._effort}} if self._effort else {}
        prompt = _system_blocks(system, context)
        if self._thinking:
            extra["thinking"] = {"type": "adaptive"}
        try:
            # Streamed, not .parse(): the SDK refuses a non-streaming call
            # outright once max_tokens crosses ~21333 (its own heuristic —
            # 3600s * max_tokens / 128000 > the 600s non-streaming default —
            # unconditional, not based on how long the call actually takes),
            # and 24000 crosses that. Found for real: raising max_tokens from
            # 8000 (see the ValidationError catch below for why) worked in
            # every test that only counted tokens, then crashed outright on
            # the first genuine long-context glossing call this session.
            with self._client.messages.stream(
                model=self._model,
                max_tokens=MAX_OUTPUT_TOKENS,
                system=prompt,
                messages=_messages(request, images),
                output_format=schema,
                **extra,
            ) as stream:
                try:
                    response = stream.get_final_message()
                except ValidationError:
                    self._report_unusable(stream, schema)
                    raise
                self._report(schema, response.usage, "answered", stream.response.headers)
        except (TypeError, anthropic.AuthenticationError) as error:
            # The SDK raises a bare TypeError when no credential source exists.
            if isinstance(error, TypeError) and "authentication" not in str(error):
                raise
            raise ProviderError(
                "no Anthropic credentials: set ANTHROPIC_API_KEY or run `ant auth login`"
            ) from error
        except anthropic.BadRequestError as error:
            if self._thinking and "adaptive thinking is not supported" in str(error):
                self._thinking = False
                return self.ask(system, request, schema, context, images)
            self._report_error(schema, error)
            raise ProviderError(str(error)) from error
        except anthropic.AnthropicError as error:
            self._report_error(schema, error)
            raise ProviderError(str(error)) from error
        except ValidationError:
            # Truncated mid-JSON (max_tokens hit) — unusable, let the caller fall
            # back. response is a local to the SDK's own post-parser closure and
            # never reaches here, so there is no response.usage to add — counted
            # separately (see self.truncated) rather than silently dropped.
            self.truncated += 1
            return None
        self.input_tokens += response.usage.input_tokens
        self.output_tokens += response.usage.output_tokens
        self.cache_creation_input_tokens += response.usage.cache_creation_input_tokens or 0
        self.cache_read_input_tokens += response.usage.cache_read_input_tokens or 0
        return response.parsed_output

    def _report(self, schema: type[BaseModel], usage, outcome: str, headers) -> None:
        self.on_call(
            Call(
                task=schema.__name__,
                label=self.label,
                model=self.model,
                input_tokens=usage.input_tokens,
                output_tokens=usage.output_tokens,
                cache_creation_input_tokens=usage.cache_creation_input_tokens or 0,
                cache_read_input_tokens=usage.cache_read_input_tokens or 0,
                outcome=outcome,
                request_id=headers.get("request-id"),
                organization=headers.get("anthropic-organization-id"),
            )
        )

    def _report_unusable(self, stream, schema: type[BaseModel]) -> None:
        """Report an answer the SDK gave up reading, which is billed all the same.

        It stops before the event that says how long the answer was, so read on
        to that. Failing it, take the most the answer could have been.
        """
        usage = stream.current_message_snapshot.usage
        usage.output_tokens = MAX_OUTPUT_TOKENS
        try:
            for event in stream._raw_stream:
                if event.type == "message_delta":
                    usage.output_tokens = event.usage.output_tokens
        except (anthropic.AnthropicError, httpx.HTTPError):
            pass
        self._report(schema, usage, "unusable", stream.response.headers)

    def _report_error(self, schema: type[BaseModel], error: Exception) -> None:
        response = getattr(error, "response", None)
        headers = response.headers if response is not None else {}
        self.on_call(
            Call(
                task=schema.__name__,
                label=self.label,
                model=self.model,
                outcome=f"{type(error).__name__}: {str(error)[:200]}",
                request_id=headers.get("request-id"),
                organization=headers.get("anthropic-organization-id"),
            )
        )

    def count_input_tokens(
        self,
        system: str | None,
        request: str,
        schema: type[Schema],
        context: str | None = None,
        images: Sequence[Picture] = (),
    ) -> int:
        """Real input-token count for a call shaped like ``ask`` would send it.

        ``count_tokens`` is a free endpoint — used by ``redaction/estimate.py``
        to build a cost estimate without spending anything. Mirrors ``ask``'s
        own request construction (system/context/effort/thinking, including
        its adaptive-thinking fallback) so the count matches what a real call
        would actually be billed for. ``system=None`` omits the system prompt
        entirely (context must then be ``None`` too) — the estimator's way of
        isolating a bare request's own token cost from the cached system+context
        prefix, since Anthropic's ``cache_control`` on the context block caches
        everything before and including it, system prompt included.
        """
        extra = {"output_config": {"effort": self._effort}} if self._effort else {}
        if self._thinking:
            extra["thinking"] = {"type": "adaptive"}
        try:
            result = self._client.messages.count_tokens(
                model=self._model,
                system=anthropic.omit if system is None else _system_blocks(system, context),
                messages=_messages(request, images),
                output_format=schema,
                **extra,
            )
        except anthropic.BadRequestError as error:
            if self._thinking and "adaptive thinking is not supported" in str(error):
                self._thinking = False
                return self.count_input_tokens(system, request, schema, context, images)
            raise ProviderError(str(error)) from error
        except anthropic.AnthropicError as error:
            raise ProviderError(str(error)) from error
        return result.input_tokens


class OpenAIProvider:
    """OpenAI proper, or any OpenAI-compatible server via ``base_url``.

    ``effort`` maps to ``reasoning_effort``. It matters enormously for local
    reasoning models: gpt-oss at default effort copies notes verbatim into
    digressions, at high effort it actually respeaks them.
    """

    def __init__(self, model: str, base_url: str | None = None, effort: str | None = None) -> None:
        self.label = (
            f"openai/{model}"
            + (f"@{base_url}" if base_url else "")
            + (f"+effort={effort}" if effort else "")
        )
        self.input_tokens = 0
        self.output_tokens = 0
        self._model = self.model_id = model
        self._effort = effort
        api_key = os.environ.get("OPENAI_API_KEY")
        if api_key is None and base_url is not None:
            api_key = "unused"  # local servers accept anything
        # A local server grinding through a reasoning model can legitimately
        # take far longer per paragraph than the SDK's 10-minute default.
        timeout = 3600.0 if base_url is not None else openai.NOT_GIVEN
        try:
            self._client = openai.OpenAI(api_key=api_key, base_url=base_url, timeout=timeout)
        except openai.OpenAIError as error:
            raise ProviderError(
                "no OpenAI credentials: set OPENAI_API_KEY (or pass --base-url for a local server)"
            ) from error

    def ask(
        self,
        system: str,
        request: str,
        schema: type[Schema],
        context: str | None = None,
        images: Sequence[Picture] = (),
    ) -> Schema | None:
        extra = {"reasoning_effort": self._effort} if self._effort else {}
        prompt = system if context is None else f"{system}\n\n{context}"
        content: list[ChatCompletionContentPartParam] = []
        for image in images:
            url = f"data:{image.media_type};base64,{image.encoded}"
            content.append({"type": "text", "text": f"Picture {image.name}:"})
            content.append({"type": "image_url", "image_url": {"url": url}})
        content.append({"type": "text", "text": request})
        try:
            completion = self._client.chat.completions.parse(
                model=self._model,
                messages=[
                    {"role": "system", "content": prompt},
                    {"role": "user", "content": content if images else request},
                ],
                response_format=schema,
                **extra,
            )
        except openai.AuthenticationError as error:
            raise ProviderError("no OpenAI credentials: set OPENAI_API_KEY") from error
        except openai.LengthFinishReasonError:
            return None  # truncated mid-JSON — unusable, let the caller fall back
        except openai.APIError as error:
            raise ProviderError(str(error)) from error
        if completion.usage is not None:
            self.input_tokens += completion.usage.prompt_tokens
            self.output_tokens += completion.usage.completion_tokens
        return completion.choices[0].message.parsed


PROVIDERS: dict[str, type[AnthropicProvider] | type[OpenAIProvider]] = {
    "anthropic": AnthropicProvider,
    "openai": OpenAIProvider,
}

# Anthropic defaults name a family, not a version: AnthropicProvider resolves
# it to the newest release on every run (Fable is deliberately not a default).
DEFAULT_MODELS = {
    "anthropic": "claude-opus",
    "openai": "gpt-5.1",
}

# Language tagging is classification, not composition — code is cheap,
# tokens aren't, so the interpreter defaults to the cheap tier.
TAGGING_MODELS = {
    "anthropic": "claude-haiku",
    "openai": "gpt-5-mini",
}
