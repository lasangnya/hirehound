"""LlmClient logic with a scripted fake provider: no network, no cost."""

from collections.abc import Sequence
from decimal import Decimal

import pytest
from pydantic import BaseModel

from api.config import Settings
from api.llm import (
    BudgetExceededError,
    ConfigLlmError,
    InvalidOutputError,
    LlmClient,
    Message,
    OutputTruncatedError,
    Purpose,
    TransientLlmError,
)
from api.llm.call_log import CallRecord
from api.llm.client import build_providers
from api.llm.pricing import UnknownModelPriceError
from api.llm.types import EmbeddingResponse, ProviderResponse, ToolCall, ToolSpec
from api.models import LlmCallStatus

SMALL, STRONG, FALLBACK = "gpt-6-luna", "gpt-6.2-sol", "gpt-6.1-terra"
MESSAGES = [Message(role="user", content="Extract the skills.")]


class Skills(BaseModel):
    skills: list[str]


class FakeProvider:
    """Returns scripted results in order: a string is a reply, an exception is raised."""

    name = "fake"

    def __init__(self, *script: str | ProviderResponse | Exception) -> None:
        self.script = list(script)
        self.calls: list[tuple[str, list[Message]]] = []
        self.tools: list[list[str]] = []  # tool names sent with each call

    async def complete(
        self,
        *,
        model: str,
        messages: Sequence[Message],
        schema: type[BaseModel] | None,
        max_output_tokens: int,
        timeout_s: float,
        tools: Sequence[ToolSpec] = (),
    ) -> ProviderResponse:
        self.calls.append((model, list(messages)))
        self.tools.append([tool.name for tool in tools])
        step = self.script.pop(0)
        if isinstance(step, Exception):
            raise step
        if isinstance(step, ProviderResponse):
            return step
        return ProviderResponse(text=step, input_tokens=1000, output_tokens=100)

    async def embed(
        self, *, model: str, texts: Sequence[str], timeout_s: float
    ) -> EmbeddingResponse:
        """Pops the script too: an exception is raised, anything else means
        "answer with one small vector per text"."""
        self.calls.append((model, [Message(role="user", content=t) for t in texts]))
        step = self.script.pop(0)
        if isinstance(step, Exception):
            raise step
        return EmbeddingResponse(
            vectors=[[float(len(t)), 1.0] for t in texts], input_tokens=10 * len(texts)
        )


class MemoryCallLog:
    def __init__(self, spent: Decimal = Decimal(0)) -> None:
        self.records: list[CallRecord] = []
        self.spent = spent

    async def record(self, record: CallRecord) -> None:
        self.records.append(record)

    async def spent_this_month(self) -> Decimal:
        return self.spent


def make_client(
    provider: FakeProvider, log: MemoryCallLog | None = None, **overrides: object
) -> tuple[LlmClient, MemoryCallLog, list[float]]:
    log = log or MemoryCallLog()
    sleeps: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)

    options: dict[str, object] = {
        "small_model": SMALL,
        "strong_model": STRONG,
        "fallback_model": FALLBACK,
        "monthly_budget_usd": Decimal("5"),
        "sleep": fake_sleep,
    } | overrides
    client = LlmClient({"openai": provider}, log, **options)  # type: ignore[arg-type]
    return client, log, sleeps


async def test_structured_output_is_validated_and_logged() -> None:
    client, log, _ = make_client(FakeProvider('{"skills": ["Python", "SQL"]}'))

    result = await client.generate(Purpose.CV_PARSE, MESSAGES, Skills)

    assert result.value == Skills(skills=["Python", "SQL"])
    assert result.model == SMALL  # cv_parse is a small-tier purpose
    assert result.used_fallback is False
    # gpt-6-luna: 1000 * $0.10 + 100 * $0.50 per 1M = $0.00015
    assert result.cost_usd == Decimal("0.000150")
    [record] = log.records
    assert record.status is LlmCallStatus.OK
    assert record.purpose == "cv_parse"
    assert record.cost_usd == Decimal("0.000150")
    assert record.request is not None and record.request["schema"] == "Skills"


async def test_strong_purposes_use_the_strong_model() -> None:
    provider = FakeProvider("Dear team, ...")
    client, _, _ = make_client(provider)

    result = await client.generate_text(Purpose.COVER_LETTER, MESSAGES)

    assert result.value == "Dear team, ..."
    assert provider.calls[0][0] == STRONG


async def test_transient_errors_are_retried_with_backoff() -> None:
    provider = FakeProvider(
        TransientLlmError("429 slow down"), TransientLlmError("timeout"), '{"skills": []}'
    )
    client, log, sleeps = make_client(provider)

    result = await client.generate(Purpose.CV_PARSE, MESSAGES, Skills)

    assert result.value.skills == []
    assert [r.status for r in log.records] == [
        LlmCallStatus.ERROR,
        LlmCallStatus.ERROR,
        LlmCallStatus.OK,
    ]
    # 1s then 2s, each plus up to 25% jitter
    assert 1 <= sleeps[0] <= 1.25
    assert 2 <= sleeps[1] <= 2.5


async def test_falls_back_when_retries_run_out() -> None:
    errors = [TransientLlmError("503")] * 3  # first try + 2 retries
    provider = FakeProvider(*errors, '{"skills": ["Go"]}')
    client, log, _ = make_client(provider)

    result = await client.generate(Purpose.CV_PARSE, MESSAGES, Skills)

    assert result.used_fallback is True
    assert result.model == FALLBACK
    assert log.records[-1].status is LlmCallStatus.FALLBACK
    assert log.records[-1].model == FALLBACK


async def test_config_errors_do_not_fall_back() -> None:
    provider = FakeProvider(ConfigLlmError("401 bad key"))
    client, log, _ = make_client(provider)

    with pytest.raises(ConfigLlmError):
        await client.generate(Purpose.CV_PARSE, MESSAGES, Skills)
    assert len(provider.calls) == 1  # no retry, no fallback: same key would fail
    assert log.records[0].error == "ConfigLlmError: 401 bad key"


async def test_invalid_output_gets_one_repair_attempt() -> None:
    provider = FakeProvider('{"skills": "Python"}', '{"skills": ["Python"]}')
    client, log, _ = make_client(provider)

    result = await client.generate(Purpose.CV_PARSE, MESSAGES, Skills)

    assert result.value.skills == ["Python"]
    # The repair call shows the model its bad answer and the validation error
    _, repair_messages = provider.calls[1]
    assert repair_messages[-2] == Message(role="assistant", content='{"skills": "Python"}')
    assert "skills" in repair_messages[-1].content and "list" in repair_messages[-1].content
    # Both calls are paid for, logged and summed in the result
    assert [r.status for r in log.records] == [LlmCallStatus.ERROR, LlmCallStatus.OK]
    assert result.cost_usd == Decimal("0.000300")


async def test_still_invalid_after_repair_tries_the_fallback_then_fails() -> None:
    provider = FakeProvider("not json", "still not json", "nope", "never")
    client, _, _ = make_client(provider)

    with pytest.raises(InvalidOutputError):
        await client.generate(Purpose.CV_PARSE, MESSAGES, Skills)
    assert [model for model, _ in provider.calls] == [SMALL, SMALL, FALLBACK, FALLBACK]


async def test_budget_reached_blocks_the_call() -> None:
    provider = FakeProvider('{"skills": []}')
    client, _, _ = make_client(provider, MemoryCallLog(spent=Decimal("5.000001")))

    with pytest.raises(BudgetExceededError, match="HIREHOUND_LLM_MONTHLY_BUDGET_USD"):
        await client.generate(Purpose.CV_PARSE, MESSAGES, Skills)
    assert provider.calls == []


def test_models_without_a_price_fail_at_startup() -> None:
    with pytest.raises(UnknownModelPriceError):
        make_client(FakeProvider(), small_model="gpt-imaginary")


async def test_each_model_goes_to_its_own_provider() -> None:
    local = FakeProvider("not json", "still not json")  # local model keeps failing
    local.name = "ollama"
    remote = FakeProvider('{"skills": ["Go"]}')
    remote.name = "openai"
    log = MemoryCallLog()
    client = LlmClient(
        {"ollama": local, "openai": remote},
        log,
        small_model="ollama/qwen3:8b",
        strong_model=STRONG,
        fallback_model=FALLBACK,
        monthly_budget_usd=Decimal("5"),
    )

    result = await client.generate(Purpose.CV_PARSE, MESSAGES, Skills)

    # Ollama gets the name without the prefix; OpenAI is the fallback
    assert [model for model, _ in local.calls] == ["qwen3:8b", "qwen3:8b"]
    assert [model for model, _ in remote.calls] == [FALLBACK]
    assert result.used_fallback is True
    assert [(r.provider, r.model, r.cost_usd) for r in log.records] == [
        ("ollama", "ollama/qwen3:8b", Decimal(0)),  # local calls are free but logged
        ("ollama", "ollama/qwen3:8b", Decimal(0)),
        ("openai", FALLBACK, Decimal("0.001500")),
    ]


def test_models_without_a_provider_fail_at_startup() -> None:
    with pytest.raises(ConfigLlmError, match="ollama/qwen3:8b"):
        make_client(FakeProvider(), small_model="ollama/qwen3:8b")


def settings(**values: object) -> Settings:
    return Settings(database_url="postgresql+psycopg://x@localhost/x", **values)  # type: ignore[arg-type]


def test_all_local_models_need_no_openai_key() -> None:
    providers = build_providers(
        settings(
            openai_api_key=None,
            llm_small_model="ollama/qwen3:8b",
            llm_strong_model="ollama/qwen3:32b",
            llm_fallback_model=None,
            # Embeddings too (a real setup would also need a matching vector size)
            llm_embedding_model="ollama/nomic-embed-text",
        )
    )
    assert list(providers) == ["ollama"]


def test_any_openai_model_needs_the_key() -> None:
    with pytest.raises(ConfigLlmError, match="HIREHOUND_OPENAI_API_KEY"):
        build_providers(
            settings(openai_api_key=None, llm_small_model="ollama/qwen3:8b")  # strong is OpenAI
        )


def embed_client(
    provider: FakeProvider, budget: Decimal = Decimal("5")
) -> tuple[LlmClient, MemoryCallLog]:
    client, log, _ = make_client(
        provider, embedding_model="text-embedding-3-small", monthly_budget_usd=budget
    )
    return client, log


async def test_embed_returns_one_vector_per_text_and_logs_the_cost() -> None:
    client, log = embed_client(FakeProvider("ok"))

    result = await client.embed(Purpose.EMBED_JOB, ["Python", "Kotlin and Compose"])

    assert result.vectors == [[6.0, 1.0], [18.0, 1.0]]  # the fake: [len(text), 1]
    assert result.input_tokens == 20
    assert result.cost_usd == Decimal("0.000000")  # 20 tokens at $0.02 per 1M rounds to 0
    [record] = log.records
    assert (record.purpose, record.status, record.input_tokens) == ("embed_job", "ok", 20)
    assert record.request == {"model": "text-embedding-3-small", "texts": 2, "chars": 24}
    assert record.response is None  # vectors aren't stored as payload


async def test_embed_retries_but_never_falls_back() -> None:
    provider = FakeProvider(*[TransientLlmError("503")] * 3)
    client, log = embed_client(provider)

    with pytest.raises(TransientLlmError):
        await client.embed(Purpose.EMBED_JOB, ["Python"])
    # 1 try + 2 retries, all on the embedding model: another model's vectors
    # wouldn't be comparable with the stored ones
    assert [model for model, _ in provider.calls] == ["text-embedding-3-small"] * 3
    assert len(log.records) == 3


async def test_embed_nothing_makes_no_call() -> None:
    provider = FakeProvider()
    client, _ = embed_client(provider)

    assert (await client.embed(Purpose.EMBED_JOB, [])).vectors == []
    assert provider.calls == []


async def test_embed_without_an_embedding_model_is_a_config_error() -> None:
    client, _, _ = make_client(FakeProvider())

    with pytest.raises(ConfigLlmError, match="HIREHOUND_LLM_EMBEDDING_MODEL"):
        await client.embed(Purpose.EMBED_JOB, ["Python"])


async def test_embed_checks_the_budget() -> None:
    client, _ = embed_client(FakeProvider("ok"), budget=Decimal("0"))

    with pytest.raises(BudgetExceededError):
        await client.embed(Purpose.EMBED_JOB, ["Python"])


async def test_cut_off_output_is_logged_with_its_cost_then_falls_back() -> None:
    cut = ProviderResponse(text='{"skills": ["Py', input_tokens=2000, output_tokens=4096)
    provider = FakeProvider(OutputTruncatedError("cut off", cut), '{"skills": ["Python"]}')
    client, log, _ = make_client(provider)

    result = await client.generate(Purpose.CV_PARSE, MESSAGES, Skills)

    assert result.used_fallback is True
    first = log.records[0]
    assert (first.status, first.input_tokens, first.output_tokens) == (
        LlmCallStatus.ERROR,
        2000,
        4096,
    )
    # gpt-6-luna: 2000 * $0.10 + 4096 * $0.50 per 1M = $0.002248, paid although it failed
    assert first.cost_usd == Decimal("0.002248")


class LookUp(BaseModel):
    query: str


async def test_chat_returns_the_tool_calls_without_running_them() -> None:
    call = ToolCall(id="call_1", name="look_up", arguments='{"query": "Kotlin"}')
    provider = FakeProvider(
        ProviderResponse(text="", tool_calls=[call], input_tokens=1000, output_tokens=100)
    )
    client, log, _ = make_client(provider)
    tools = [ToolSpec(name="look_up", description="Search", parameters=LookUp)]

    result = await client.chat(Purpose.APPLY_AGENT, MESSAGES, tools)

    assert result.value == Message(role="assistant", content="", tool_calls=[call])
    assert result.model == SMALL  # the agent's own steps use the small model
    assert provider.tools == [["look_up"]]
    [record] = log.records
    assert record.request is not None and record.request["tools"] == ["look_up"]


async def test_chat_without_tools_is_a_mistake() -> None:
    client, _, _ = make_client(FakeProvider())

    with pytest.raises(ValueError, match="at least one tool"):
        await client.chat(Purpose.APPLY_AGENT, MESSAGES, [])


def test_plain_messages_log_as_before() -> None:
    """The eval replay cache hashes as_log(): a plain message must not gain keys."""
    assert Message(role="user", content="hi").as_log() == {"role": "user", "content": "hi"}
