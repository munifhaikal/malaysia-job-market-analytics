"""
Shared OpenAI Client Layer (.env-Driven Model Resolution & FinOps Telemetry)

Provides a single reusable OpenAI helper across the whole project:
  - Phase 3 ETL (backend/etl/analytics/loader.py): Structured extraction via Pydantic.
  - Benchmark & 3-way comparisons (backend/benchmarks/).
  - Phase 5 Conversational AI / Text-to-SQL: Structured or plain-text responses.

Features:
  - Loads model aliases, reasoning model registry, and allowlist from `.env`.
  - Automatically applies `reasoning_effort` for reasoning models (`gpt-6-luna`,
    `gpt-5.6-luna`) and resolves it to `"none"` for non-reasoning models
    (`gpt-4.1-mini`).
  - Wraps OpenAI with Langfuse tracing when installed and configured.
  - Tracks prompt, cached, output, reasoning, total tokens, and latency_ms.
"""

import os
import time
from pathlib import Path
from typing import Any, Optional

from dotenv import load_dotenv
from pydantic import BaseModel

try:
    from langfuse import get_client, observe
    from langfuse.openai import OpenAI
    LANGFUSE_AVAILABLE = True
except ImportError:
    from openai import OpenAI
    LANGFUSE_AVAILABLE = False

    def observe(*args, **kwargs):
        def decorator(func):
            return func
        return decorator

    def get_client():
        return None


PROJECT_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(PROJECT_ROOT / ".env", override=True)

DEFAULT_MODEL = (
    os.getenv("OPENAI_MODEL")
    or os.getenv("OPENAI_API_KEY_MODEL")
    or os.getenv("OPENAI_MODEL_FAST")
    or "gpt-4.1-mini"
)
DEFAULT_REASONING_EFFORT = os.getenv("OPENAI_REASONING_EFFORT", "low")
VALID_REASONING_EFFORTS = {"low", "medium", "high", "default", "none"}

_SHARED_CLIENT: Optional[OpenAI] = None


def _get_default_model_live() -> str:
    return (
        os.getenv("OPENAI_MODEL")
        or os.getenv("OPENAI_API_KEY_MODEL")
        or os.getenv("OPENAI_MODEL_FAST")
        or "gpt-4.1-mini"
    )


def get_model_aliases() -> dict[str, str]:
    """Return mapping of semantic role aliases to configured OpenAI model IDs."""
    fast = os.getenv("OPENAI_MODEL_FAST", "gpt-4.1-mini").strip()
    reasoning = os.getenv("OPENAI_MODEL_REASONING", "gpt-6-luna").strip()
    reasoning_alt = os.getenv("OPENAI_MODEL_REASONING_ALT", "gpt-5.6-luna").strip()
    return {
        "fast": fast,
        "mini": fast,
        "reasoning": reasoning,
        "luna": reasoning,
        "reasoning_alt": reasoning_alt,
        "default": _get_default_model_live().strip(),
    }


def get_reasoning_models() -> set[str]:
    """Return lowercased set of reasoning-capable model names from `.env`."""
    raw = os.getenv("OPENAI_REASONING_MODELS", "gpt-6-luna,gpt-5.6-luna")
    return {item.strip().lower() for item in raw.split(",") if item.strip()}


def get_allowed_models() -> set[str]:
    """Return lowercased allowlist from `.env` (empty set disables allowlist check)."""
    raw = os.getenv("OPENAI_ALLOWED_MODELS", "")
    return {item.strip().lower() for item in raw.split(",") if item.strip()}


def resolve_model(model: Optional[str] = None) -> str:
    """Resolve an alias or model name and validate against `OPENAI_ALLOWED_MODELS`."""
    candidate = (model or _get_default_model_live()).strip()
    aliases = get_model_aliases()
    resolved = aliases.get(candidate.lower(), candidate)

    allowed = get_allowed_models()
    if allowed and resolved.lower() not in allowed:
        raise ValueError(
            f"Model '{resolved}' is not in OPENAI_ALLOWED_MODELS ({sorted(allowed)})."
        )
    return resolved


def is_reasoning_model(model: str) -> bool:
    """Return True if `model` is registered as a reasoning model."""
    name = model.strip().lower()
    configured = get_reasoning_models()
    if configured:
        return (name in configured) or name.startswith(("o1", "o3"))
    return ("luna" in name) or name.startswith(("o1", "o3"))


def resolve_reasoning_effort(
    model: str,
    reasoning_effort: Optional[str] = "low",
) -> tuple[Optional[str], str]:
    """
    Determine the API `reasoning_effort` parameter and the canonical log label.

    Returns:
        (api_param, log_label):
          - Non-reasoning models always return `(None, "none")`.
          - Reasoning models with `"low"`, `"medium"`, `"high"` return `(eff, eff)`.
          - Reasoning models with `"default"` or `None` return `(None, "default")`.
          - Reasoning models with `"none"` return `(None, "none")`.
    """
    if not is_reasoning_model(model):
        return None, "none"

    eff = "default" if reasoning_effort is None else str(reasoning_effort).strip().lower()
    if eff not in VALID_REASONING_EFFORTS:
        raise ValueError(
            f"Invalid reasoning_effort '{reasoning_effort}'. "
            f"Expected one of {sorted(VALID_REASONING_EFFORTS)}."
        )

    if eff in ("low", "medium", "high"):
        return eff, eff
    if eff == "default":
        return None, "default"
    return None, "none"


def get_openai_client(force_new: bool = False) -> OpenAI:
    """Return a lazily cached OpenAI (Langfuse-instrumented when available) client."""
    global _SHARED_CLIENT
    if _SHARED_CLIENT is None or force_new:
        api_key = os.getenv("OPENAI_API_KEY")
        if not api_key:
            raise RuntimeError("OPENAI_API_KEY is missing from .env")
        base_url = os.getenv("OPENAI_BASE_URL")
        _SHARED_CLIENT = OpenAI(api_key=api_key, base_url=base_url)
    return _SHARED_CLIENT


def flush_langfuse(verbose: bool = True) -> None:
    """Safely flush pending Langfuse traces to the configured server."""
    if not LANGFUSE_AVAILABLE:
        return
    try:
        lf_client = get_client()
        if lf_client:
            lf_client.flush()
            if verbose:
                host = os.getenv("LANGFUSE_HOST") or os.getenv("LANGFUSE_BASE_URL") or "http://localhost:3000"
                print(f"  Langfuse: traces flushed to server at {host}")
    except Exception as exc:
        if verbose:
            print(f"  Langfuse flush warning: {exc}")


def _extract_usage_dict(
    completion: Any,
    latency_ms: int,
    model: str,
    logged_effort: str,
    trace_name: str,
) -> dict[str, Any]:
    usage = getattr(completion, "usage", None)
    inp_toks = getattr(usage, "prompt_tokens", 0) or 0
    out_toks = getattr(usage, "completion_tokens", 0) or 0
    cached_toks = getattr(
        getattr(usage, "prompt_tokens_details", None), "cached_tokens", 0
    ) or 0
    reasoning_toks = getattr(
        getattr(usage, "completion_tokens_details", None), "reasoning_tokens", 0
    ) or 0
    return {
        "model": model,
        "reasoning_effort": logged_effort,
        "trace_name": trace_name,
        "input": inp_toks,
        "cached": cached_toks,
        "output": out_toks,
        "reasoning": reasoning_toks,
        "total": inp_toks + out_toks,
        "latency_ms": latency_ms,
    }


@observe(name="openai-call")
def call_openai(
    system_prompt: str,
    user_prompt: str,
    model: Optional[str] = None,
    reasoning_effort: Optional[str] = DEFAULT_REASONING_EFFORT,
    response_format: Optional[type[BaseModel]] = None,
    max_retries: int = 3,
    client: Optional[OpenAI] = None,
    trace_name: str = "openai-call",
) -> tuple[Any, dict[str, Any]]:
    """
    Call an OpenAI model (alias or ID) with retries, reasoning control, and FinOps telemetry.

    Returns `(parsed_model_or_text, usage_info)` where `usage_info` contains:
    `model`, `reasoning_effort`, `trace_name`, `input`, `cached`, `output`, `reasoning`, `total`, `latency_ms`.
    """
    resolved_model = resolve_model(model)
    api_effort, logged_effort = resolve_reasoning_effort(resolved_model, reasoning_effort)
    active_client = client or get_openai_client()

    last_error: Optional[Exception] = None
    for attempt in range(1, max_retries + 1):
        try:
            kwargs: dict[str, Any] = {
                "model": resolved_model,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
            }
            if api_effort is not None:
                kwargs["reasoning_effort"] = api_effort

            def _invoke(call_kwargs: dict[str, Any]):
                if response_format is not None:
                    return active_client.beta.chat.completions.parse(
                        **call_kwargs, response_format=response_format
                    )
                return active_client.chat.completions.create(**call_kwargs)

            t0 = time.perf_counter()
            try:
                completion = _invoke(kwargs)
            except Exception as param_err:
                if api_effort is not None and "reasoning_effort" in str(param_err).lower():
                    api_effort = None
                    logged_effort = "none"
                    kwargs.pop("reasoning_effort", None)
                    t0 = time.perf_counter()
                    completion = _invoke(kwargs)
                else:
                    raise
            latency_ms = int((time.perf_counter() - t0) * 1000)

            msg = completion.choices[0].message
            if getattr(msg, "refusal", None):
                raise ValueError(f"OpenAI refused extraction: {msg.refusal}")

            if response_format is not None:
                if msg.parsed is None:
                    raise ValueError(
                        f"OpenAI response could not be parsed into {response_format.__name__}"
                    )
                result = msg.parsed
            else:
                result = msg.content

            usage_info = _extract_usage_dict(
                completion, latency_ms, resolved_model, logged_effort, trace_name
            )
            return result, usage_info
        except Exception as exc:
            last_error = exc
            if attempt < max_retries:
                wait = 2 * (2 ** (attempt - 1))
                print(f"    Attempt {attempt} failed ({type(exc).__name__}: {exc}). Retrying in {wait}s...")
                time.sleep(wait)

    raise last_error


def call_openai_multi(
    system_prompt: str,
    user_prompt: str,
    configs: list[dict[str, Any]],
    response_format: Optional[type[BaseModel]] = None,
    max_retries: int = 3,
    delay: float = 0.0,
    client: Optional[OpenAI] = None,
) -> list[dict[str, Any]]:
    """
    Sequentially evaluate multiple OpenAI model configurations against the same input.

    Each item in `configs` supports `model`, optional `reasoning_effort`,
    optional `system_prompt` / `response_format` / `trace_name` overrides.
    """
    active_client = client or get_openai_client()
    results = []
    for idx, cfg in enumerate(configs):
        res, usage = call_openai(
            system_prompt=cfg.get("system_prompt", system_prompt),
            user_prompt=cfg.get("user_prompt", user_prompt),
            model=cfg.get("model"),
            reasoning_effort=cfg.get("reasoning_effort", DEFAULT_REASONING_EFFORT),
            response_format=cfg.get("response_format", response_format),
            max_retries=max_retries,
            client=active_client,
            trace_name=cfg.get("trace_name", "openai-multi-eval"),
        )
        results.append({"config": cfg, "result": res, "usage": usage})
        if delay > 0 and idx < len(configs) - 1:
            time.sleep(delay)
    return results
