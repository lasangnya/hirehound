"""LlmClient: the one way the app talks to language models.

    result = await llm.generate(Purpose.CV_PARSE, messages, ParsedCv)
    result.value  # a validated ParsedCv

Per call it: checks the monthly budget, picks the model for the purpose's tier
and the provider from the model's name (see routing.py), retries transient
errors with exponential backoff, validates the output (one repair attempt),
falls back to another model if needed, and logs every attempt to llm_calls
with tokens, cost and latency.
"""

import asyncio
import functools
import logging
import random
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ValidationError

from api.config import Settings
from api.db import get_sessionmaker
from api.llm.call_log import CallLog, CallRecord, DbCallLog
from api.llm.errors import (
    BudgetExceededError,
    ConfigLlmError,
    InvalidOutputError,
    LlmError,
    OutputTruncatedError,
    PermanentLlmError,
    TransientLlmError,
)
from api.llm.pricing import cost_usd, price_for
from api.llm.providers.base import Provider
from api.llm.providers.ollama import OllamaProvider
from api.llm.providers.openai import OpenAIProvider
from api.llm.routing import ProviderName, parse_model
from api.llm.types import (
    EmbeddingResponse,
    EmbedResult,
    LlmResult,
    Message,
    ProviderResponse,
    Purpose,
    Tier,
    ToolSpec,
)
from api.models import LlmCallStatus

logger = logging.getLogger(__name__)

REPAIR_PROMPT = (
    "Your previous answer did not match the required JSON schema. "
    "Validation errors:\n{errors}\n\nReply again with only the corrected JSON."
)

Sleep = Callable[[float], Awaitable[None]]


@dataclass
class _Totals:
    """Adds up all calls that produced one result (e.g. first try + repair)."""

    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: Decimal = Decimal(0)
    latency_ms: int = 0

    def add(self, response: ProviderResponse, cost: Decimal, latency_ms: int) -> None:
        self.input_tokens += response.input_tokens
        self.output_tokens += response.output_tokens
        self.cost_usd += cost
        self.latency_ms += latency_ms


@dataclass
class _InvalidOutput(Exception):
    text: str
    error: ValidationError
    totals: _Totals = field(default_factory=_Totals)


class LlmClient:
    def __init__(
        self,
        providers: Mapping[ProviderName, Provider],
        call_log: CallLog,
        *,
        small_model: str,
        strong_model: str,
        fallback_model: str | None,
        monthly_budget_usd: Decimal,
        embedding_model: str | None = None,
        max_retries: int = 2,
        timeout_s: float = 60,
        max_output_tokens: int = 4096,
        retry_base_delay_s: float = 1.0,
        sleep: Sleep = asyncio.sleep,  # tests pass a fake to skip waiting
    ) -> None:
        self._providers = providers
        self._log = call_log
        self._models = {Tier.SMALL: small_model, Tier.STRONG: strong_model}
        self._fallback = fallback_model
        self._embedding_model = embedding_model
        self._budget = monthly_budget_usd
        self._max_retries = max_retries
        self._timeout_s = timeout_s
        self._max_output_tokens = max_output_tokens
        self._base_delay = retry_base_delay_s
        self._sleep = sleep
        # Fail at startup, not on the first call, if a model can't be served
        for model in (small_model, strong_model, fallback_model, embedding_model):
            if model:
                price_for(model)
                if parse_model(model).provider not in providers:
                    raise ConfigLlmError(f"no provider set up for model {model!r}")

    async def generate[T: BaseModel](
        self, purpose: Purpose, messages: Sequence[Message], schema: type[T]
    ) -> LlmResult[T]:
        """Structured output: the result is validated against `schema`."""
        return await self._run(purpose, messages, schema)

    async def generate_text(self, purpose: Purpose, messages: Sequence[Message]) -> LlmResult[str]:
        """Free text (e.g. a cover letter draft)."""
        return await self._run(purpose, messages, None)

    async def chat(
        self, purpose: Purpose, messages: Sequence[Message], tools: Sequence[ToolSpec]
    ) -> LlmResult[Message]:
        """One turn with tools: the result is the assistant's message, with the
        tool calls it asks for (if any). Running them is the caller's job.
        The calls' arguments are not validated here: the caller checks them
        against each tool's model and reports errors back to the model."""
        if not tools:
            raise ValueError("chat() needs at least one tool; use generate_text() instead")
        return await self._run(purpose, messages, None, tools)

    async def embed(self, purpose: Purpose, texts: Sequence[str]) -> EmbedResult:
        """One vector per text, in order, from the embedding model.

        Retried on transient errors, but never sent to the fallback model:
        another model's vectors live in a different space and couldn't be
        compared with the ones already stored.
        """
        if self._embedding_model is None:
            raise ConfigLlmError("no embedding model set (HIREHOUND_LLM_EMBEDDING_MODEL)")
        if not texts:
            return EmbedResult(
                vectors=[], model=self._embedding_model, input_tokens=0,
                cost_usd=Decimal(0), latency_ms=0,
            )  # fmt: skip
        await self._check_budget()
        model = self._embedding_model
        started = time.monotonic()
        response = await self._with_retries(lambda: self._embed_attempt(purpose, model, texts))
        return EmbedResult(
            vectors=response.vectors,
            model=model,
            input_tokens=response.input_tokens,
            cost_usd=cost_usd(model, response.input_tokens, 0, 0),
            latency_ms=_ms_since(started),
        )

    # --- internals

    async def _check_budget(self) -> None:
        spent = await self._log.spent_this_month()
        if spent >= self._budget:
            raise BudgetExceededError(
                f"spent ${spent} of ${self._budget} this month "
                "(raise HIREHOUND_LLM_MONTHLY_BUDGET_USD to continue)"
            )

    async def _run(
        self,
        purpose: Purpose,
        messages: Sequence[Message],
        schema: type[Any] | None,
        tools: Sequence[ToolSpec] = (),
    ) -> LlmResult[Any]:
        await self._check_budget()

        primary = self._models[purpose.tier]
        models = [primary]
        if self._fallback and self._fallback != primary:
            models.append(self._fallback)

        for index, model in enumerate(models):
            is_fallback = index > 0
            try:
                return await self._with_repair(purpose, model, messages, schema, tools, is_fallback)
            except LlmError as error:
                if not error.fallback_useful or is_fallback or len(models) == 1:
                    raise
                logger.warning("model %s failed (%s), trying fallback %s", model, error, models[1])
        raise AssertionError("unreachable")

    async def _with_repair(
        self,
        purpose: Purpose,
        model: str,
        messages: Sequence[Message],
        schema: type[Any] | None,
        tools: Sequence[ToolSpec],
        is_fallback: bool,
    ) -> LlmResult[Any]:
        """Call once; if the output fails validation, show the model its errors once."""
        totals = _Totals()
        conversation = list(messages)
        for round_number in (1, 2):
            try:
                attempt = functools.partial(
                    self._attempt, purpose, model, conversation, schema, tools, is_fallback,
                    totals,
                )  # fmt: skip
                value = await self._with_retries(attempt)
            except _InvalidOutput as invalid:
                if round_number == 2:
                    raise InvalidOutputError(str(invalid.error)) from invalid.error
                conversation += [
                    Message(role="assistant", content=invalid.text),
                    Message(role="user", content=REPAIR_PROMPT.format(errors=invalid.error)),
                ]
                continue
            return LlmResult[Any](
                value=value,
                model=model,
                used_fallback=is_fallback,
                input_tokens=totals.input_tokens,
                output_tokens=totals.output_tokens,
                cost_usd=totals.cost_usd,
                latency_ms=totals.latency_ms,
            )
        raise AssertionError("unreachable")

    async def _with_retries[R](self, call: Callable[[], Awaitable[R]]) -> R:
        """Retry transient errors: wait 1s, 2s, 4s... (plus jitter) between attempts.
        `call` makes one attempt (and logs it)."""
        for attempt in range(self._max_retries + 1):
            try:
                return await call()
            except TransientLlmError:
                if attempt == self._max_retries:
                    raise
                delay = self._base_delay * 2**attempt
                # Jitter: random extra wait so many clients don't retry in lockstep
                await self._sleep(delay + random.uniform(0, delay / 4))
        raise AssertionError("unreachable")

    async def _attempt(
        self,
        purpose: Purpose,
        model: str,
        messages: Sequence[Message],
        schema: type[Any] | None,
        tools: Sequence[ToolSpec],
        is_fallback: bool,
        totals: _Totals,
    ) -> Any:
        """One provider call, validated and logged."""
        request: dict[str, Any] = {
            "model": model,
            "messages": [m.as_log() for m in messages],
            "schema": schema.__name__ if schema else None,
            "max_output_tokens": self._max_output_tokens,
        }
        if tools:
            request["tools"] = [tool.name for tool in tools]
        ref = parse_model(model)
        provider = self._providers[ref.provider]
        started = time.monotonic()
        try:
            response = await provider.complete(
                model=ref.name,
                messages=messages,
                schema=schema,
                max_output_tokens=self._max_output_tokens,
                timeout_s=self._timeout_s,
                tools=tools,
            )
        except OutputTruncatedError as error:
            # A cut-off answer is paid for: log its tokens and cost, count it in totals
            cut = error.response
            cost = cost_usd(model, cut.input_tokens, cut.cached_input_tokens, cut.output_tokens)
            totals.add(cut, cost, _ms_since(started))
            await self._record(
                provider, purpose, model, LlmCallStatus.ERROR, started, request,
                response=cut, cost=cost, error=error,
            )  # fmt: skip
            raise
        except LlmError as error:
            await self._record(
                provider, purpose, model, LlmCallStatus.ERROR, started, request, error=error
            )
            raise

        latency_ms = _ms_since(started)
        cost = cost_usd(
            model, response.input_tokens, response.cached_input_tokens, response.output_tokens
        )
        totals.add(response, cost, latency_ms)

        value: Any = response.text
        if tools:
            value = Message(role="assistant", content=response.text, tool_calls=response.tool_calls)
        elif schema is not None:
            try:
                value = schema.model_validate_json(response.text)
            except ValidationError as error:
                # Still logged with its cost: invalid output is paid for too
                await self._record(
                    provider, purpose, model, LlmCallStatus.ERROR, started, request,
                    response=response, cost=cost, error=InvalidOutputError(str(error)),
                )  # fmt: skip
                raise _InvalidOutput(response.text, error) from error

        status = LlmCallStatus.FALLBACK if is_fallback else LlmCallStatus.OK
        await self._record(
            provider, purpose, model, status, started, request, response=response, cost=cost
        )
        return value

    async def _embed_attempt(
        self, purpose: Purpose, model: str, texts: Sequence[str]
    ) -> EmbeddingResponse:
        """One embeddings call, logged. Payloads keep the texts' count, not the
        vectors (6 KB of numbers each, useless for debugging)."""
        ref = parse_model(model)
        provider = self._providers[ref.provider]
        request = {"model": model, "texts": len(texts), "chars": sum(map(len, texts))}
        started = time.monotonic()
        try:
            response = await provider.embed(model=ref.name, texts=texts, timeout_s=self._timeout_s)
        except LlmError as error:
            await self._record(
                provider, purpose, model, LlmCallStatus.ERROR, started, request, error=error
            )
            raise
        if len(response.vectors) != len(texts):
            mismatch = PermanentLlmError(f"{len(response.vectors)} vectors for {len(texts)} texts")
            await self._record(
                provider, purpose, model, LlmCallStatus.ERROR, started, request, error=mismatch
            )
            raise mismatch
        cost = cost_usd(model, response.input_tokens, 0, 0)
        await self._record(
            provider, purpose, model, LlmCallStatus.OK, started, request,
            response=response, cost=cost,
        )  # fmt: skip
        return response

    async def _record(
        self,
        provider: Provider,
        purpose: Purpose,
        model: str,
        status: LlmCallStatus,
        started: float,
        request: dict[str, Any],
        *,
        response: ProviderResponse | EmbeddingResponse | None = None,
        cost: Decimal = Decimal(0),
        error: LlmError | None = None,
    ) -> None:
        latency_ms = _ms_since(started)
        input_tokens = response.input_tokens if response else 0
        output_tokens = response.output_tokens if isinstance(response, ProviderResponse) else 0
        text = response.text if isinstance(response, ProviderResponse) else None
        # Metadata only in the app log: never prompt or response text
        logger.info(
            "llm %s %s %s: %s in / %s out tokens, $%s, %d ms",
            purpose, model, status, input_tokens, output_tokens, cost, latency_ms,
        )  # fmt: skip
        await self._log.record(
            CallRecord(
                provider=provider.name,
                model=model,
                purpose=purpose.value,
                status=status,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                latency_ms=latency_ms,
                cost_usd=cost,
                error=f"{type(error).__name__}: {error}" if error else None,
                request=request,
                response=text,
            )
        )


def _ms_since(started: float) -> int:
    return round((time.monotonic() - started) * 1000)


def build_providers(settings: Settings) -> dict[ProviderName, Provider]:
    """Only the providers the configured models use. The OpenAI key is needed
    only if a model is an OpenAI one (all-local setups need no key)."""
    models = (
        settings.llm_small_model,
        settings.llm_strong_model,
        settings.llm_fallback_model,
        settings.llm_embedding_model,
    )
    needed = {parse_model(m).provider for m in models if m}
    providers: dict[ProviderName, Provider] = {}
    if "openai" in needed:
        if settings.openai_api_key is None:
            raise ConfigLlmError(
                "HIREHOUND_OPENAI_API_KEY is not set (add it to .env, "
                "or use only ollama/... models)"
            )
        providers["openai"] = OpenAIProvider(
            api_key=settings.openai_api_key.get_secret_value(),
            base_url=settings.openai_base_url,
        )
    if "ollama" in needed:
        providers["ollama"] = OllamaProvider(base_url=settings.ollama_base_url)
    return providers


def build_llm_client(settings: Settings) -> LlmClient:
    """The app's client, from settings."""
    return LlmClient(
        build_providers(settings),
        DbCallLog(get_sessionmaker(), store_payloads=settings.llm_store_payloads),
        small_model=settings.llm_small_model,
        strong_model=settings.llm_strong_model,
        fallback_model=settings.llm_fallback_model,
        monthly_budget_usd=settings.llm_monthly_budget_usd,
        max_retries=settings.llm_max_retries,
        timeout_s=settings.llm_timeout_s,
        max_output_tokens=settings.llm_max_output_tokens,
        embedding_model=settings.llm_embedding_model,
    )
