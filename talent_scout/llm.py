"""Prepare each provider independently, then chain compatible runnables."""

import json
import logging
import os
import re
from collections.abc import Sequence
from functools import lru_cache, partial
from uuid import UUID
from typing import Any
from threading import BoundedSemaphore
from contextlib import nullcontext
from langchain_core.exceptions import OutputParserException
from .validation import validate_draft
from .config import CONCURRENCY, llm_cache_enabled

from dotenv import load_dotenv
from langchain_core.callbacks import BaseCallbackHandler
from langchain.chat_models import init_chat_model
from langchain_core.language_models import BaseChatModel
from langchain_core.rate_limiters import InMemoryRateLimiter
from langchain_core.runnables import Runnable, RunnableLambda
from pydantic import BaseModel, ValidationError
from tenacity import Retrying, retry_if_exception, stop_after_attempt, wait_exponential

from .config import MODEL_ATTEMPTS, PROVIDER_RPM, ROOT, TIMEOUT, TOKEN_LIMIT
from .response_cache import cache_key, decode_response, encode_response, get_cached, set_cached

logger = logging.getLogger(__name__)
_batch_slots = BoundedSemaphore(CONCURRENCY)


class ProviderAttemptError(Exception):
    """Carry only sanitized metadata from one failed writer provider attempt."""

    def __init__(self, diagnostic: dict) -> None:
        self.diagnostic = diagnostic
        super().__init__(diagnostic["error_message"])


class ProviderFallbackError(Exception):
    """Expose sanitized failures after all configured writer providers are exhausted."""

    def __init__(self, failures: list[dict]) -> None:
        self.failures = failures
        super().__init__("All configured write_brief providers failed.")


class TokenUsageCapture(BaseCallbackHandler):
    """Capture actual chat model calls and usage for one graph node invocation."""

    def __init__(self) -> None:
        self.calls = 0
        self.input_tokens = 0
        self.output_tokens = 0
        self.started_run_ids: set[UUID] = set()

    def on_chat_model_start(self, serialized, messages, *, run_id: UUID, **kwargs) -> None:
        self.calls += len(messages)
        self.started_run_ids.add(run_id)

    def on_llm_start(self, serialized, prompts, *, run_id: UUID, **kwargs) -> None:
        if run_id not in self.started_run_ids:
            self.calls += len(prompts)
            self.started_run_ids.add(run_id)

    def on_llm_end(self, response, **kwargs) -> None:
        for group in response.generations:
            if not group:
                continue
            message = getattr(group[0], "message", None)
            usage = getattr(message, "usage_metadata", None) or {}
            metadata = getattr(message, "response_metadata", {}) or {}
            token_usage = metadata.get("token_usage", {})
            self.input_tokens += int(usage.get("input_tokens", token_usage.get("prompt_tokens", 0)))
            self.output_tokens += int(
                usage.get("output_tokens", token_usage.get("completion_tokens", 0))
            )

    def receipt(self) -> dict[str, int]:
        """Return JSON-ready counters, with a call fallback for adapters lacking callbacks."""
        return {
            "calls": self.calls,
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
        }


# Local .env.example is not included in Vercel deployments, so keep working defaults here.
DEFAULT_MODELS = {
    "gemini": {
        "intake": "gemini-3.1-flash-lite",
        "plan_search": "gemini-3.1-flash-lite",
        "fetch_agent": "gemini-3.1-flash-lite",
        "analyze_batch": "gemini-3.1-flash-lite",
        "write_brief": "gemini-3.5-flash-lite",
    },
    "groq": {
        "intake": "openai/gpt-oss-20b",
        "plan_search": "openai/gpt-oss-20b",
        "fetch_agent": "openai/gpt-oss-20b",
        "analyze_batch": "openai/gpt-oss-20b",
        "write_brief": "openai/gpt-oss-120b",
    },
    "nvidia": {"write_brief": "nvidia/nemotron-3.5-super-vl-120b-a12b"},
}


@lru_cache
def limiter(provider: str) -> InMemoryRateLimiter:
    """Share a single request budget across that provider's concurrent batches."""
    return InMemoryRateLimiter(requests_per_second=PROVIDER_RPM[provider] / 60, max_bucket_size=1)


def candidates(node: str) -> list[tuple[str, str, Any]]:
    """Build configured providers in preference order; model IDs come from the environment."""
    load_dotenv(ROOT / ".env")
    result = []
    provider_order = (
        [("nvidia", "openai"), ("gemini", "google_genai"), ("groq", "groq")]
        if node == "write_brief"
        else [("gemini", "google_genai"), ("groq", "groq"), ("nvidia", "openai")]
    )
    for provider, adapter in provider_order:
        # NIM leads report writing when configured; other graph nodes keep NVIDIA opt-in.
        if (
            provider == "nvidia"
            and node != "write_brief"
            and os.getenv("SCOUT_ENABLE_NVIDIA") != "1"
        ):
            continue
        key = os.getenv(provider.upper() + "_API_KEY")
        if not key:
            continue
        variable = f"{provider}_{node}_MODEL".upper()
        model = os.getenv(variable) or DEFAULT_MODELS.get(provider, {}).get(node)
        if not model:
            raise ValueError(f"Missing {variable}. Set a model for this provider and node.")
        options = (
            {"base_url": "https://integrate.api.nvidia.com/v1", "use_responses_api": False}
            if provider == "nvidia"
            else {}
        )
        chat = init_chat_model(
            model,
            model_provider=adapter,
            api_key=key,
            max_tokens=TOKEN_LIMIT[node],
            max_retries=0,
            timeout=TIMEOUT,
            rate_limiter=limiter(provider),
            **options,
        )
        result.append((provider, model, chat))
    return result


def rate_limited(exc: BaseException) -> bool:
    """Recognize HTTP and Google SDK quota errors without logging sensitive messages."""
    status = getattr(exc, "status_code", None) or getattr(exc, "code", None)
    return status == 429 or getattr(getattr(exc, "response", None), "status_code", None) == 429


def failure_message(exc: BaseException) -> str:
    """Map provider text to short fixed labels; never forward raw exception details."""
    message = str(exc).casefold()
    if rate_limited(exc) or "429" in message or "quota" in message:
        return "429 quota"
    if any(
        word in message for word in ("api key", "missing key", "unauthorized", "authentication")
    ):
        return "missing key"
    if any(
        word in message for word in ("model not found", "unknown model", "model does not exist")
    ):
        return "model not found"
    if any(
        phrase in message
        for phrase in ("numeric claims", "numeric-guard", "digits or percentages")
    ):
        return "numeric-guard rejection"
    if isinstance(exc, (ValidationError, OutputParserException)):
        return "schema validation failed"
    return "provider request failed"


def failure_record(receipt: dict, exc: BaseException, calls: int = 1) -> dict:
    """Keep only provider identity, safe model IDs, counters, and a fixed failure label."""
    model = safe_model_identifier(receipt["model"])
    return receipt | {
        "model": model,
        "calls": calls,
        "input_tokens": 0,
        "output_tokens": 0,
        "cache_hit": False,
        "failed": True,
        "error_class": type(exc).__name__,
        "error_message": failure_message(exc),
    }


def safe_model_identifier(model: str) -> str:
    """Keep ordinary model IDs but replace URL-like or credential-like values."""
    name = str(model)
    if not re.fullmatch(r"[A-Za-z0-9_.:/-]{1,120}", name) or "://" in name:
        return "configured-model"
    return name


def missing_writer_providers() -> list[dict]:
    """Represent skipped default providers as missing-key diagnostics, without key values."""
    load_dotenv(ROOT / ".env")
    providers = ["nvidia", "gemini", "groq"]
    missing = []
    for provider in providers:
        if os.getenv(f"{provider.upper()}_API_KEY"):
            continue
        model = os.getenv(f"{provider.upper()}_WRITE_BRIEF_MODEL")
        model = safe_model_identifier(
            model or DEFAULT_MODELS.get(provider, {}).get("write_brief", "configured-model")
        )
        missing.append(
            {
                "node": "write_brief",
                "provider": provider,
                "model": model,
                "calls": 0,
                "input_tokens": 0,
                "output_tokens": 0,
                "cache_hit": False,
                "failed": True,
                "error_class": "MissingKeyError",
                "error_message": "missing key",
            }
        )
    return missing


def run_writer_providers(
    value: Any,
    config: dict,
    *,
    chain: list[Runnable],
    missing: list[dict],
) -> tuple[Any, dict]:
    """Try writers in order and return the failed-provider audit with the first success."""
    failures = list(missing)
    for provider in chain:
        try:
            result, receipt = provider.invoke(value, config=config)
        except ProviderAttemptError as exc:
            failures.append(exc.diagnostic)
            continue
        except Exception as exc:
            failures.append(
                failure_record(
                    {"node": "write_brief", "provider": "unknown", "model": "unknown"}, exc
                )
            )
            continue
        return result, receipt | {"provider_failures": failures}
    raise ProviderFallbackError(failures)


def invoke_provider(
    messages: list, *, bound: Runnable, receipt: dict, schema: type[BaseModel] | None
) -> tuple[Any, dict]:
    """Retry quota errors briefly, then let the next bound provider handle failure."""
    key = cache_key(receipt["node"], receipt["provider"], receipt["model"], messages)
    if llm_cache_enabled():
        cached = get_cached(key)
        if cached is not None:
            try:
                value = decode_response(cached)
                value = validate_output(value, messages, receipt["node"], schema)
                return value, receipt | {
                    "calls": 0,
                    "input_tokens": 0,
                    "output_tokens": 0,
                    "cache_hit": True,
                }
            except Exception:
                # A schema change can invalidate an old record; a normal call will replace it.
                pass
    retry = Retrying(
        stop=stop_after_attempt(MODEL_ATTEMPTS),
        wait=wait_exponential(max=4),
        retry=retry_if_exception(rate_limited),
        reraise=True,
    )
    usage = TokenUsageCapture()
    try:
        with _batch_slots if receipt["node"] == "analyze_batch" else nullcontext():
            value = checked_output(messages, bound, receipt["node"], schema, retry, usage)
    except Exception as exc:
        if receipt["node"] != "write_brief":
            raise
        diagnostic = failure_record(receipt, exc, max(usage.receipt()["calls"], 1))
        raise ProviderAttemptError(diagnostic) from None
    if llm_cache_enabled():
        encoded = encode_response(value)
        if encoded is not None:
            set_cached(key, encoded)
    logger.info("%s served by %s/%s", receipt["node"], receipt["provider"], receipt["model"])
    counts = usage.receipt()
    counts["calls"] = max(counts["calls"], 1)
    return value, receipt | counts | {"cache_hit": False}


def checked_output(
    messages: list,
    bound: Runnable,
    node: str,
    schema: type[BaseModel] | None,
    retry: Retrying,
    usage: TokenUsageCapture,
) -> Any:
    """Give this provider one correction before the enclosing runnable tries its fallback."""
    original = messages
    for attempt in range(2):
        try:
            value = retry(bound.invoke, messages, config={"callbacks": [usage]})
            return validate_output(value, original, node, schema)
        except (ValueError, OutputParserException) as exc:
            if attempt or not schema:
                raise
            cause = str(exc)[:140] if type(exc) is ValueError else type(exc).__name__
            if isinstance(exc, ValidationError):
                cause = ", ".join(
                    f"{e['loc']}: {e['type']}" for e in exc.errors(include_input=False)[:4]
                )
            messages = [
                ("system", original[0][1] + f" Previous output failed: {cause}. Correct it."),
                original[-1],
            ]


def validate_output(value: Any, messages: list, node: str, schema: type[BaseModel] | None) -> Any:
    """Apply identical schema and domain checks to fresh and cached outputs."""
    original = messages
    if schema:
        value = schema.model_validate(value)
    if node == "analyze_batch" and value.batch_id != json.loads(original[-1][1])["batch_id"]:
        raise ValueError("Return the supplied batch_id exactly")
    if node == "write_brief":
        value = validate_draft(value, json.loads(original[-1][1]))
    return value


def extract_json(text: str) -> str:
    """Strip reasoning tags and code fences so chatty models still yield parseable JSON."""
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S)
    text = re.sub(r"```(?:json)?", "", text)
    start, end = text.find("{"), text.rfind("}")
    return text[start : end + 1] if start != -1 and end > start else text


def json_text_runnable(chat: BaseChatModel, schema: type[BaseModel]) -> Runnable:
    """Ask for plain JSON and parse it ourselves; tool-calling is unreliable on some NIM models."""
    contract = json.dumps(schema.model_json_schema(), ensure_ascii=False)

    def run(messages: list, config=None) -> Any:
        role, text = messages[0]
        prompt = [
            (role, f"{text}\nReply with ONLY one JSON object, no prose, matching: {contract}"),
            *messages[1:],
        ]
        reply = chat.invoke(prompt, config=config)
        content = reply.content
        if isinstance(content, list):
            content = "".join(c.get("text", "") if isinstance(c, dict) else str(c) for c in content)
        try:
            return schema.model_validate_json(extract_json(content or ""))
        except ValidationError as exc:
            raise OutputParserException(f"Invalid JSON: {exc.error_count()} errors") from exc

    return RunnableLambda(run)


def get_model(
    node: str,
    *,
    schema: type[BaseModel] | None = None,
    tools: list | None = None,
    providers: Sequence[tuple[str, str, Any]] | None = None,
) -> Runnable:
    """Bind each model's schema or tools before with_fallbacks hides adapter methods."""
    chain = []
    for provider, name, chat in candidates(node) if providers is None else providers:
        options = (
            {"method": "function_calling"}
            if provider == "nvidia" and isinstance(chat, BaseChatModel)
            else {}
        )
        if tools:
            bound = chat.bind_tools(tools)
        elif provider == "nvidia" and node == "write_brief" and isinstance(chat, BaseChatModel):
            bound = json_text_runnable(chat, schema)
        else:
            bound = chat.with_structured_output(schema, **options)
        receipt = {"node": node, "provider": provider, "model": name}
        chain.append(
            RunnableLambda(partial(invoke_provider, bound=bound, receipt=receipt, schema=schema))
        )
    if not chain:
        raise ValueError("No configured model provider. Use --offline for the fixture walkthrough.")
    if node == "write_brief":
        missing = missing_writer_providers() if providers is None else []
        return RunnableLambda(partial(run_writer_providers, chain=chain, missing=missing))
    return chain[0].with_fallbacks(chain[1:])


def structured(
    model: Runnable, schema: type[BaseModel], instruction: str, data: dict
) -> tuple[Any, dict]:
    """Keep untrusted request or posting data in the user message."""
    value, receipt = model.invoke(
        [("system", instruction), ("human", json.dumps(data, ensure_ascii=False))]
    )
    return schema.model_validate(value), receipt
