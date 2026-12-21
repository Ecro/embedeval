"""EmbedEval LLM client interface."""

import json
import logging
import re
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any, NamedTuple

import litellm
from litellm.exceptions import (
    RateLimitError,
    ServiceUnavailableError,
)
from litellm.exceptions import (
    Timeout as LitellmTimeout,
)

from embedeval.models import LLMResponse, TokenUsage

logger = logging.getLogger(__name__)

MOCK_C_CODE = """\
#include <zephyr/kernel.h>
#include <zephyr/sys/printk.h>

void main(void) {
    printk("Hello from EmbedEval mock\\n");
    while (1) {
        k_sleep(K_SECONDS(1));
    }
}
"""

CLAUDE_CODE_PREFIX = "claude-code://"


# Format-neutral: the same retry serves C programs, Kconfig fragments,
# devicetree overlays, udev rules and Yocto recipes. A C-specific suffix
# contradicted every non-C prompt and its answer replaced the first one.
_PROSE_RETRY_SUFFIX = (
    "\n\nIMPORTANT: Respond with ONLY the requested file content in a single "
    "fenced code block. No prose, no explanations, no setup instructions."
)

# Reasoning effort is part of what is measured: the default differs between
# models and CLI releases (Opus 5.6 defaults to medium). A model string may
# pin it, ``claude-code://claude-opus-5-6@high``; because the suffix stays in
# the model name, runs at different efforts never merge in the tracker.
EFFORT_LEVELS = ("low", "medium", "high", "xhigh", "max")


class ModelCallError(RuntimeError):
    """No answer from the model under test; says nothing about its ability.

    Rate limits, timeouts, a signed-out CLI, or an answer another model
    served. The runner records the sample as invalid instead of as a failure.
    """


class ModelRefusalError(RuntimeError):
    """The model under test declined the request (``stop_reason: refusal``).

    Scored as a failure, like any missing answer, but reported by name:
    safety classifiers can decline benign security firmware tasks.
    """


def split_effort(model: str) -> tuple[str, str | None]:
    """``("claude-opus-5-6", "high")`` from ``claude-opus-5-6@high``.

    Only a known effort level counts as a suffix: provider model ids may
    contain ``@`` themselves (Vertex AI's ``claude-...@20250929``).
    """
    base, sep, suffix = model.rpartition("@")
    if sep and suffix in EFFORT_LEVELS:
        return base, suffix
    return model, None


# `claude -p` is a coding agent: started in the repository it loads
# CLAUDE.md and auto-memory and can read cases/ (references, checks) with
# its tools. Benchmark calls must see the prompt and nothing else, like the
# litellm path (one user message, no system prompt).
CLAUDE_CODE_ISOLATION_ARGS = (
    "--tools",
    "",
    "--strict-mcp-config",
    "--setting-sources",
    "",
    "--no-session-persistence",
    "--system-prompt",
    "",
    # A flagged request must end in a refusal, not in another model's answer.
    "--settings",
    '{"switchModelsOnFlag": false}',
)


def call_model(
    model: str,
    prompt: str,
    context_files: list[str] | None = None,
    context_pack: str | None = None,
    timeout: float = 900.0,
    max_retries: int = 3,
    rate_limit_delay: float = 1.0,
) -> LLMResponse:
    """Call an LLM model and return generated code.

    Supports three modes:
    - "mock": Returns a mock response (echoes prompt-prefix into the C body so
      callers can verify what the model actually saw — used by Context Quality
      Mode smoke tests).
    - "claude-code://MODEL": Uses `claude -p` CLI with subscription (no API key).
      e.g. "claude-code://sonnet", "claude-code://opus", "claude-code://haiku"
    - Any other string: Uses litellm (requires API keys).

    Args:
        context_pack: Run-wide context (e.g. team's CLAUDE.md or expert pack)
            prepended to every prompt. Distinct from per-case `context_files`.
            See docs/CONTEXT-QUALITY-MODE.md for usage.

    If the first response looks like prose (no C-family tokens), retry once
    with a stronger "code only" instruction appended to the prompt.
    """
    full_prompt = _build_full_prompt(prompt, context_files, context_pack)

    if model == "mock":
        return _mock_response(full_prompt)

    def _dispatch(p: str) -> LLMResponse:
        if model.startswith(CLAUDE_CODE_PREFIX):
            return _call_claude_code(model, p, timeout)
        return _call_litellm(model, p, timeout, max_retries, rate_limit_delay)

    response = _dispatch(full_prompt)

    if _looks_like_prose(response.generated_code, response.raw_text):
        logger.warning(
            "LLM %s returned prose (len=%d). Retrying once with code-only hint.",
            model,
            len(response.generated_code),
        )
        response = _dispatch(full_prompt + _PROSE_RETRY_SUFFIX)

    return response


def _looks_like_prose(text: str, raw_text: str = "") -> bool:
    """Return True if the extracted text lacks C-family code markers.

    Conservative heuristic — triggers retry only when no recognizable C
    tokens exist in the response. Avoids false positives on valid but
    minimal C (e.g. single-function responses). A reply that put anything
    in a fenced code block is never prose: Kconfig fragments, overlays,
    udev rules and recipes carry no C markers.
    """
    if not text or not text.strip():
        return True
    if _FENCE_RE.search(raw_text):
        return False
    code_markers = (
        "#include",
        "int main",
        "void main",
        "static ",
        "struct ",
        "typedef ",
        "return ",
        "printk(",
        "printf(",
    )
    return not any(m in text for m in code_markers)


class _ClaudeCodeResult(NamedTuple):
    """Parsed `claude -p --output-format json` payload."""

    text: str
    input_tokens: int
    output_tokens: int
    cost_usd: float
    is_error: bool
    refused: bool = False
    # Models that produced output, most output tokens first; empty when the
    # CLI does not report usage per model.
    served_models: tuple[str, ...] = ()


def _served_models(payload: dict[str, Any]) -> tuple[str, ...]:
    """Models that wrote output for this call, from the CLI's ``modelUsage``."""
    usage = payload.get("modelUsage")
    if not isinstance(usage, dict):
        return ()
    output = {
        name: entry.get("outputTokens") or 0
        for name, entry in usage.items()
        if isinstance(entry, dict)
    }
    ranked = sorted(output, key=lambda name: output[name], reverse=True)
    return tuple(name for name in ranked if output[name] > 0)


def _is_model(requested: str, served: str) -> bool:
    """Whether ``served`` is the model the run asked for.

    ``served`` is a full id, possibly dated or suffixed
    (``claude-haiku-5-5-20260101``, ``claude-opus-5-6[1m]``); ``requested``
    may be an alias (``sonnet``), which names a family. A version must end
    where the requested one does: ``claude-opus-5`` is not ``claude-opus-5-6``.
    """
    if not requested.startswith("claude-"):
        return requested.split("[")[0] in served
    base = re.escape(requested.split("[")[0])
    return re.search(rf"{base}(?:-\d{{8}})?(?![\w-])", served) is not None


def _parse_claude_code_json(stdout: str) -> _ClaudeCodeResult:
    """Extract the result entry from `claude -p --output-format json` output.

    Current CLI versions emit a single result *object*; older ones emitted a
    *list* of events. Both shapes are accepted — iterating the dict form as if
    it were an event list yields bare key strings and blows up on `.get`,
    which silently turned every case into FAIL@L0 (2026-09-08 opus5 run).

    Unparseable output falls back to raw stdout so `call_model`'s prose-retry
    still sees something to work with.
    """
    try:
        payload = json.loads(stdout)
    except (json.JSONDecodeError, TypeError) as exc:
        logger.warning("Failed to parse claude -p JSON output: %s", exc)
        return _ClaudeCodeResult(stdout, 0, 0, 0.0, False)

    events = payload if isinstance(payload, list) else [payload]
    for event in events:
        if not isinstance(event, dict) or event.get("type") != "result":
            continue
        usage = event.get("usage") or {}
        # Cache writes bill as input too: counting only input_tokens +
        # cache_read reports ~0 for the first call of a run, when the whole
        # system prompt is a cache write.
        input_tokens = (
            usage.get("input_tokens", 0)
            + usage.get("cache_read_input_tokens", 0)
            + usage.get("cache_creation_input_tokens", 0)
        )
        subtype = event.get("subtype")
        return _ClaudeCodeResult(
            text=event.get("result") or "",
            input_tokens=input_tokens,
            output_tokens=usage.get("output_tokens", 0),
            cost_usd=event.get("total_cost_usd") or 0.0,
            is_error=bool(event.get("is_error")) or subtype not in (None, "success"),
            refused=event.get("stop_reason") == "refusal",
            served_models=_served_models(event),
        )

    logger.warning("claude -p JSON output carried no result entry")
    return _ClaudeCodeResult(stdout, 0, 0, 0.0, False)


def _call_claude_code(
    model: str,
    prompt: str,
    timeout: float,
    max_retries: int = 2,
) -> LLMResponse:
    """Call Claude via `claude -p` CLI (uses subscription, no API key).

    Retries on timeout, non-zero exit, and error results (rate limits and
    transient API errors surface as one of those) — a 200+ case run would
    otherwise lose the sample to a hiccup that a second call fixes.

    Raises:
        ModelRefusalError: the model declined; a retry would be declined too.
        ModelCallError: no answer, or one that another model wrote.
    """
    claude_model, effort = split_effort(model.removeprefix(CLAUDE_CODE_PREFIX))

    cmd = ["claude", "-p", "--output-format", "json", *CLAUDE_CODE_ISOLATION_ARGS]
    if claude_model:
        cmd.extend(["--model", claude_model])
    if effort:
        cmd.extend(["--effort", effort])

    last_failure = "no attempt made"

    for attempt in range(1, max_retries + 1):
        logger.info(
            "Claude Code call: model=%s (attempt %d/%d)",
            claude_model or "default",
            attempt,
            max_retries,
        )
        start = time.monotonic()

        try:
            # An empty working directory: nothing to discover or read.
            with tempfile.TemporaryDirectory(prefix="embedeval_llm_") as workdir:
                result = subprocess.run(
                    cmd,
                    input=prompt,
                    capture_output=True,
                    text=True,
                    errors="replace",
                    timeout=timeout,
                    cwd=workdir,
                )
        except subprocess.TimeoutExpired as exc:
            if attempt < max_retries:
                logger.warning("claude -p timed out (attempt %d), retrying...", attempt)
                continue
            raise ModelCallError(
                f"claude -p timed out after {timeout}s ({max_retries} attempts)"
            ) from exc

        elapsed = time.monotonic() - start

        # An error result still arrives as JSON, with a non-zero exit code.
        has_payload = result.returncode == 0 or result.stdout.lstrip().startswith(
            ("{", "[")
        )
        if not has_payload:
            last_failure = f"exit {result.returncode}: {result.stderr}"
        else:
            parsed = _parse_claude_code_json(result.stdout)
            if parsed.refused:
                raise ModelRefusalError(f"{model} refused: {parsed.text[:500]}")
            served = parsed.served_models
            if served and claude_model and not _is_model(claude_model, served[0]):
                last_failure = f"answered by {served[0]}, not {claude_model}"
            elif result.returncode == 0 and not parsed.is_error:
                return LLMResponse(
                    model=model,
                    generated_code=_extract_code(parsed.text),
                    token_usage=TokenUsage(
                        input_tokens=parsed.input_tokens,
                        output_tokens=parsed.output_tokens,
                        total_tokens=parsed.input_tokens + parsed.output_tokens,
                    ),
                    cost_usd=parsed.cost_usd,
                    duration_seconds=elapsed,
                    raw_text=parsed.text,
                )
            else:
                last_failure = f"error result: {parsed.text[:500]}"

        if attempt < max_retries:
            logger.warning("claude -p failed (%s), retrying...", last_failure)
            continue

    raise ModelCallError(
        f"claude -p failed after {max_retries} attempts: {last_failure}"
    )


def _call_litellm(
    model: str,
    prompt: str,
    timeout: float,
    max_retries: int,
    rate_limit_delay: float,
) -> LLMResponse:
    """Call LLM via litellm (requires API keys)."""
    base_model, effort = split_effort(model)
    extra: dict[str, Any] = {"reasoning_effort": effort} if effort else {}
    last_error: Exception | None = None
    for attempt in range(1, max_retries + 1):
        try:
            logger.info(
                "LLM call attempt %d/%d to model %s",
                attempt,
                max_retries,
                model,
            )
            start = time.monotonic()
            response = litellm.completion(
                model=base_model,
                messages=[{"role": "user", "content": prompt}],
                timeout=timeout,
                **extra,
            )
            elapsed = time.monotonic() - start

            choice = response.choices[0]
            if choice.finish_reason in ("refusal", "content_filter"):
                raise ModelRefusalError(f"{model} refused ({choice.finish_reason})")
            raw: str = choice.message.content or ""
            content: str = _extract_code(raw)
            usage = response.usage
            input_tokens = usage.prompt_tokens if usage else 0
            output_tokens = usage.completion_tokens if usage else 0
            total_tokens = input_tokens + output_tokens

            return LLMResponse(
                model=model,
                generated_code=content,
                token_usage=TokenUsage(
                    input_tokens=input_tokens,
                    output_tokens=output_tokens,
                    total_tokens=total_tokens,
                ),
                cost_usd=_litellm_cost(response, model),
                duration_seconds=elapsed,
                raw_text=raw,
            )
        except (KeyboardInterrupt, SystemExit, ModelRefusalError):
            raise
        except (
            RateLimitError,
            ServiceUnavailableError,
            LitellmTimeout,
            ConnectionError,
        ) as exc:
            last_error = exc
            logger.warning(
                "LLM call attempt %d failed (retryable): %s",
                attempt,
                exc,
            )
            if attempt < max_retries:
                time.sleep(rate_limit_delay)
        except Exception as exc:
            logger.error("LLM call failed (non-retryable): %s", exc)
            raise ModelCallError(
                f"Non-retryable error for model {model}: {exc}"
            ) from exc

    msg = f"All {max_retries} retries exhausted for model {model}"
    raise ModelCallError(msg) from last_error


def _litellm_cost(response: Any, model: str) -> float:
    """Cost of a call; 0.0 when litellm has no price for the model yet.

    A model released after the pinned litellm raises here. The answer is
    fine, so the missing price must not turn it into a failed sample.
    """
    try:
        return float(litellm.completion_cost(completion_response=response))
    except Exception as exc:  # noqa: BLE001
        logger.warning("No price for %s, recording cost 0: %s", model, exc)
        return 0.0


def _mock_response(full_prompt: str = "") -> LLMResponse:
    """Return a mock LLM response for testing.

    The first 200 chars of the actual prompt that would be sent to a real
    model are embedded as a C comment in the generated code. This lets
    Context Quality Mode smoke tests assert that context_pack content
    actually reaches the model layer (without burning real tokens).
    """
    prompt_excerpt = full_prompt.replace("*/", "*\\/")[:200] if full_prompt else ""
    code = MOCK_C_CODE
    if prompt_excerpt:
        code = f"/* PROMPT_PREFIX:\n{prompt_excerpt}\n*/\n\n{MOCK_C_CODE}"
    return LLMResponse(
        model="mock",
        generated_code=code,
        token_usage=TokenUsage(
            input_tokens=max(100, len(full_prompt) // 4),
            output_tokens=50,
            total_tokens=max(150, len(full_prompt) // 4 + 50),
        ),
        cost_usd=0.0,
        duration_seconds=0.01,
    )


_C_FAMILY_LANGS = {"c", "cpp", "c++", "cc", "h", "hpp", "objective-c"}
_FENCE_RE = re.compile(r"```\w*\n.*?```", re.DOTALL)


def _extract_code(text: str) -> str:
    """Extract code from LLM response, stripping markdown code blocks.

    Strategy (prevents joining prose/shell/dirtree blocks into main.c):
    1. If any block is explicitly tagged as a C-family language, return
       only those blocks joined.
    2. Otherwise return the FIRST code block only.
    3. If no fenced blocks exist, return the original text.
    """
    pattern = re.compile(r"```(\w*)\n(.*?)```", re.DOTALL)
    matches = pattern.findall(text)
    if not matches:
        return text.strip()

    c_blocks = [content for lang, content in matches if lang.lower() in _C_FAMILY_LANGS]
    if c_blocks:
        return "\n".join(c_blocks).strip()

    first_block: str = matches[0][1]
    return first_block.strip()


def _build_context(context_files: list[str]) -> str:
    """Build context string from file paths."""
    parts: list[str] = []
    for file_path in context_files:
        path = Path(file_path)
        if path.is_file():
            content = path.read_text(encoding="utf-8")
            parts.append(f"--- {path.name} ---\n{content}")
        else:
            logger.warning("Context file not found: %s", file_path)
    return "\n".join(parts)


def _build_full_prompt(
    prompt: str,
    context_files: list[str] | None,
    context_pack: str | None,
) -> str:
    """Assemble the full prompt with optional run-wide and per-case context.

    Order: context_pack (team/expert) → context_files (per-case) → prompt.
    Run-wide context comes first so it sets the frame before task-specific
    material; per-case context immediately precedes the task it references.
    """
    parts: list[str] = []
    if context_pack and context_pack.strip():
        parts.append(f"## Team Context\n\n{context_pack.strip()}")
    file_ctx = _build_context(context_files or [])
    if file_ctx:
        parts.append(file_ctx)
    parts.append(prompt)
    return "\n\n".join(parts)
