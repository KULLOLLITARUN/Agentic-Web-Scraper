"""
brain.py
~~~~~~~~
AI extraction engine — turns distilled website text into structured JSON.
Equipped with multi-model auto-failover to handle rate limits.

Everything that depends on the AI provider lives here. Groq is the default; any
service with the same kind of API (OpenAI's "chat completions") can be used
instead, through the MARKPULL_AI_* settings read by :func:`provider`.
"""

import asyncio
import json
import os
import re
import logging
from dataclasses import dataclass
from urllib.parse import urlsplit

import groq
from groq import AsyncGroq
from groq.types.chat import ChatCompletion

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = (
    "You are a precise data extraction engine. "
    "Your ONLY job is to extract structured data from website text and return it as valid JSON. "
    "Return ONLY the JSON object or array. "
    "No markdown fences, no explanation, no thinking blocks, just raw JSON."
)

# Bump when the prompt text, how a reply is requested or how a field's type is
# read (validator.parse_schema_fields) changes, so cached
# results from the old wording aren't reused (scraper.cache includes it in its key).
PROMPT_VERSION = 3

# Multi-model pool with auto-failover.
# openai/gpt-oss-120b has much higher token throughput than qwen's 1000 OTPM ceiling.
MODELS = [
    "openai/gpt-oss-120b",
    "openai/gpt-oss-20b",
    "qwen/qwen3.8-27b"
]

GROQ_URL = "https://api.groq.com/openai/v1"

# For any other provider. Its limits are not known, so the output cap is fixed
# (MARKPULL_AI_MAX_TOKENS changes it), and a model on your own PC may be slow.
OTHER_MAX_TOKENS = 8000
OTHER_TIMEOUT = 300.0

# What a request may ask for instead of a model's name, so that the app needs to
# know no names: a place in the list of models.
CHOICES = ("best", "fast", "other")

# Output token caps. Groq's free tier allows 8,000 tokens per minute per
# model, and it sometimes rejects a request (413) when prompt + max_tokens
# goes over that, so the cap shrinks as the prompt grows.
TPM_LIMIT = 8000
GPT_OSS_TOKEN_BUDGET = 6000
MIN_TOKEN_BUDGET = 1000
# Measured ~3.7 characters per token on a distilled job board page; 3.2
# overestimates the prompt so the total stays under the limit.
CHARS_PER_TOKEN = 3.2
# Wait before retrying a request rejected as too large for the TPM limit.
TOO_LARGE_RETRY_DELAY = 3
# How many times one model is retried with a smaller cap after a 413 before the
# next model is tried. Near the limit a 413 is intermittent, so one smaller
# request can be refused too; a weaker fallback model is the costlier outcome.
MAX_SHRINKS = 3
SHRINK_FACTOR = 0.6
# Extra tokens cut beyond the amount a 413 says the request was over by.
SHRINK_MARGIN = 100
# A per-minute rate limit that clears within this many seconds is waited out
# on the same model; longer waits (the daily limit) fail over instead.
MAX_RATE_WAIT = 20

# Models that accept a JSON schema as ``response_format`` (constrained output).
# Others get the plain prompt-only request.
SCHEMA_MODEL_PREFIXES = ("openai/gpt-oss",)

# JSON type for each field type validator.parse_schema_fields can return.
# Every field also allows null: the prompt tells the model to use null when
# the page has no value. A whole number is asked for as "number": held to
# "integer", the model can only cut 51.77 down to 51, and nobody would know.
_JSON_TYPES = {
    "string": "string",
    "int": "number",
    "float": "number",
    "bool": "boolean",
    "list": "array",
}

# Groq sometimes answers a schema request with a 400 "json_validate_failed"
# and an empty generation, then accepts the identical request a moment later
# (about 1 call in 4 on gpt-oss-120b). The schema is tried this many times in
# all before the request is made without it.
SCHEMA_ATTEMPTS = 2
SCHEMA_RETRY_CODE = "json_validate_failed"

# A schema's root must be an object, so a list of records is wrapped in one
# and unwrapped again before it leaves Brain.
LIST_KEY = "items"

# Error codes meaning "this particular model can't be used" — worth failing over.
MODEL_ERROR_CODES = {"model_not_found", "model_decommissioned", "model_not_active"}

# Some models write their thinking into the reply before the answer.
_THINKING_RE = re.compile(r"^\s*<think>.*?</think>\s*", re.DOTALL)
# And some put the JSON in a code block, even when held to a schema.
_CODE_BLOCK_RE = re.compile(r"^```(?:json)?\s*(.*?)\s*(?:```)?$", re.DOTALL)


class InputTooLargeError(RuntimeError):
    """The text is too long to send in one request, even with the smallest reply allowed.

    Every model in the pool shares the same per-request limit, so trying
    another one would only fail the same way. The caller can split the text
    and ask for each piece.
    """


@dataclass(frozen=True)
class Provider:
    """The AI service requests go to."""

    url: str
    key: str | None
    #: The .env setting the key comes from, named in messages.
    key_setting: str
    #: The first is tried first; the rest are backups.
    models: tuple[str, ...]
    is_groq: bool
    max_tokens: int = OTHER_MAX_TOKENS


def provider() -> Provider:
    """The provider the environment asks for: Groq, unless MARKPULL_AI_URL names another.

    A Groq key is never sent to another service: that one's key is MARKPULL_AI_KEY,
    which can be left out for a model on your own PC.
    """

    def setting(name: str) -> str:
        return os.environ.get(name, "").strip()

    url = setting("MARKPULL_AI_URL").rstrip("/").removesuffix("/chat/completions")
    key = setting("MARKPULL_AI_KEY") or None
    models = tuple(name.strip() for name in setting("MARKPULL_AI_MODELS").split(",") if name.strip())

    if not url:
        if key:
            raise ValueError("MARKPULL_AI_KEY is set without MARKPULL_AI_URL. Add the AI service's address in .env.")
        return Provider(GROQ_URL, setting("GROQ_API_KEY") or None, "GROQ_API_KEY", models or tuple(MODELS), is_groq=True)

    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError("MARKPULL_AI_URL in .env must be a full address, such as https://api.example.com/v1.")
    if not models:
        raise ValueError("MARKPULL_AI_URL is set without MARKPULL_AI_MODELS. Add the name of the model to use in .env.")
    max_tokens = setting("MARKPULL_AI_MAX_TOKENS") or str(OTHER_MAX_TOKENS)
    if not max_tokens.isdecimal() or int(max_tokens) < 1:
        raise ValueError("MARKPULL_AI_MAX_TOKENS in .env must be a whole number, such as 8000.")
    return Provider(url, key, "MARKPULL_AI_KEY", models, is_groq=False, max_tokens=int(max_tokens))


class Brain:
    """Asks the AI provider to extract structured JSON from distilled text.

    Features automatic multi-model failover to prevent 429 Rate Limit errors.
    """

    def __init__(self, api_key: str | None = None, model: str | None = None) -> None:
        self._provider = service = provider()
        api_key = api_key or service.key
        if not api_key and service.is_groq:
            raise ValueError(
                "GROQ_API_KEY environment variable is not set. "
                "Please export your Groq API key before running the scraper."
            )
        # The Groq package can talk to any address; the path is given with each request.
        self._client = AsyncGroq(
            api_key=api_key or "none",
            base_url=service.url,
            **({} if service.is_groq else {"timeout": OTHER_TIMEOUT}),
        )
        pool = list(service.models)
        if model in CHOICES:
            place = CHOICES.index(model)
            model = pool[place] if place < len(pool) else None
        # A preferred model is tried first; the rest of the pool stays as failover.
        self._models = [model] + [m for m in pool if m != model] if model else pool
        # How another provider wants its requests, learned from what it refuses.
        self._token_param = "max_tokens"
        self._send_temperature = True
        self._no_schema: set[str] = set()
        #: True when the last reply stopped at the output token limit
        #: (``finish_reason == "length"``), so its JSON was cut off.
        self.truncated = False
        #: The model that gave the last reply; not the first in the pool
        #: means the preferred model failed and a fallback answered.
        self.model_used: str | None = None

    async def extract(
        self,
        cleaned_text: str,
        schema_description: str,
        previous_error: str | None = None,
        part: tuple[int, int] | None = None,
        fields: dict[str, str] | None = None,
        expect_list: bool = True,
    ) -> str:
        """Call the LLM to extract structured data from *cleaned_text*.

        *fields* is ``{name: type}`` from the validator. When given, models that
        support it are held to a JSON schema built from it, so the reply is
        valid JSON of the right shape; the returned text is the bare list (or
        record) either way.

        Fails over to the next model on rate limits, oversized requests,
        server/network errors or an unavailable model. Errors that would hit
        every model (invalid API key, malformed request) are raised at once.

        *part* is ``(number, total)`` when *cleaned_text* is one part of a
        long page split by :mod:`scraper.chunking`.
        """
        user_parts: list[str] = [
            "## DATA SCHEMA (what to extract):",
            schema_description,
            "",
            "## WEBSITE TEXT:",
            cleaned_text,
        ]

        if part is not None:
            number, total = part
            user_parts += [
                "",
                f"## NOTE: this is part {number} of {total} of the page text.",
                "It can start or end partway through an item. Skip an item that is cut off "
                "at the very start or end of this part (it appears in full in the next or "
                "previous part). If this part has no matching items, return [].",
            ]

        if previous_error is not None:
            user_parts += [
                "",
                "## PREVIOUS ATTEMPT FAILED - FIX THIS ERROR:",
                f"{previous_error}",
                "Extract again and fix the issue.",
            ]

        user_parts.append(
            "\nExtract EVERY matching item on the page, in page order. "
            "Items that look alike (same title or company) are separate entries: include each one. "
            "Give every item every field, using null when the page has no value, "
            "and use JSON numbers/booleans (not strings) for numeric/boolean fields. "
            "If the page shows decimals for a whole-number field, keep them (51.77 stays 51.77) "
            "unless the request says to round. "
            "Return compact JSON on a single line with no indentation, "
            "and make sure every open object and array is closed."
        )
        user_prompt = "\n".join(user_parts)

        last_error = None
        self.truncated = False
        self.model_used = None
        schema = build_response_schema(fields, expect_list) if fields else None

        # Iterate through model pool with automatic failover
        for model_name in self._models:
            if self._provider.is_groq:
                token_budget = _token_budget(model_name, len(SYSTEM_PROMPT) + len(user_prompt))
            else:
                token_budget = self._provider.max_tokens

            shrinks = 0
            waited = False
            while True:
                try:
                    content = await self._request(model_name, user_prompt, token_budget, schema)
                except groq.APIError as e:
                    if _error_code(e) == "context_length_exceeded":
                        raise InputTooLargeError(
                            "This part of the page is too long for the AI model to read in one request."
                        ) from e
                    if not _should_failover(e):
                        # The same error would hit every model (bad key, bad request),
                        # so surface it instead of hiding it behind a failover.
                        raise
                    if _too_large_for_tpm(e) and shrinks < MAX_SHRINKS and token_budget > MIN_TOKEN_BUDGET:
                        # The prompt took more tokens than estimated (tables and
                        # numbers do). The same model usually takes a smaller cap
                        # a moment later, and it beats the fallback by far.
                        shrinks += 1
                        token_budget = _smaller_budget(token_budget, e)
                        logger.warning(
                            "%s: request too large for the TPM limit; retrying with budget=%d (try %d of %d).",
                            model_name, token_budget, shrinks, MAX_SHRINKS,
                        )
                        await asyncio.sleep(TOO_LARGE_RETRY_DELAY)
                        continue
                    if _too_large_for_tpm(e) and token_budget <= MIN_TOKEN_BUDGET:
                        # Refused with the smallest reply allowed: the text itself is
                        # over the limit, and so it is for every other model.
                        raise InputTooLargeError(
                            "This part of the page is too long for the AI service to read in one request."
                        ) from e
                    wait = _retry_after(e) if isinstance(e, groq.RateLimitError) else None
                    if not waited and wait is not None and wait <= MAX_RATE_WAIT:
                        # A second request soon after the first (the rest of a
                        # page, the next part) goes over the minute's tokens;
                        # the main model is worth a few seconds' wait.
                        waited = True
                        logger.warning("%s: rate limited; retrying in %.1fs.", model_name, wait)
                        await asyncio.sleep(wait)
                        continue
                    last_error = e
                    logger.warning("%s failed (%s). Failing over to next model...", model_name, e)
                    if isinstance(e, groq.RateLimitError):
                        await asyncio.sleep(1)
                    break
                if content:
                    self.model_used = model_name
                    return content
                logger.warning("Empty response from %s. Failing over to next model...", model_name)
                break

        if last_error:
            raise last_error
        raise RuntimeError("The AI service gave no usable answer. " + (
            "Try again in a moment." if self._provider.is_groq
            else "Check MARKPULL_AI_URL (it often ends in /v1) and MARKPULL_AI_MODELS in .env."
        ))

    async def _request(
        self, model_name: str, user_prompt: str, token_budget: int, schema: dict | None = None
    ) -> str:
        """One completion call; returns the reply text and sets :attr:`truncated`.

        With a *schema* and a model that supports it, the reply is held to that
        schema. A refusal Groq usually lifts on the next try (``json_validate_failed``)
        is retried with the schema; after :data:`SCHEMA_ATTEMPTS` tries, or on any other
        refusal, the call is made again without it, so a schema problem never costs
        the run.
        """
        logger.info("Attempting extraction with model %s (budget=%d tokens)...", model_name, token_budget)
        if self._provider.is_groq:
            options = _model_options(model_name)
            use_schema = schema is not None and model_name.startswith(SCHEMA_MODEL_PREFIXES)
        else:  # not known in advance, so it is tried once
            options = {}
            use_schema = schema is not None and model_name not in self._no_schema
        if use_schema:
            options["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": "extraction", "schema": schema},
            }
        attempts = SCHEMA_ATTEMPTS if use_schema else 1
        for attempt in range(1, attempts + 1):
            try:
                response = await self._create(model_name, user_prompt, token_budget, options)
                break
            except (groq.BadRequestError, groq.UnprocessableEntityError) as e:
                if not use_schema or _error_code(e) in MODEL_ERROR_CODES | {"context_length_exceeded"}:
                    raise
                if attempt < attempts and _error_code(e) == SCHEMA_RETRY_CODE:
                    logger.warning("%s: schema output refused (attempt %d of %d); trying it again.", model_name, attempt, attempts)
                    continue
                logger.warning("%s: schema output refused (%s); retrying without it.", model_name, e)
                use_schema = False
                options.pop("response_format")
                response = await self._create(model_name, user_prompt, token_budget, options)
                self._no_schema.add(model_name)
                break
        if not getattr(response, "choices", None):  # an error page or note sent as a normal answer
            logger.warning("%s: the reply holds no answer: %.200s", model_name, response)
            self.truncated = False
            return ""
        choice = response.choices[0]
        content = _THINKING_RE.sub("", choice.message.content or "").strip()
        content = _CODE_BLOCK_RE.sub(r"\1", content)
        usage = getattr(response, "usage", None)
        if usage is not None:
            logger.info(
                "%s used %s prompt + %s completion tokens (finish_reason=%s)",
                model_name,
                usage.prompt_tokens,
                usage.completion_tokens,
                getattr(choice, "finish_reason", None),
            )
        self.truncated = bool(content) and getattr(choice, "finish_reason", None) == "length"
        return _unwrap_list(content) if use_schema and schema_is_list(schema) else content

    async def _create(self, model_name: str, user_prompt: str, token_budget: int, options: dict):
        while True:
            body = {
                "model": model_name,
                "messages": [
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": user_prompt},
                ],
                self._token_param: token_budget,
                **({"temperature": 0.3} if self._send_temperature else {}),
                **options,
            }
            try:
                return await self._client.post("/chat/completions", body=body, cast_to=ChatCompletion)
            except groq.BadRequestError as e:
                if not self._adapt(e):
                    raise
                logger.info("%s refused an option (%s); asking again without it.", model_name, e)

    def _adapt(self, error: groq.BadRequestError) -> bool:
        """Change how requests are written when another provider refuses an option; False if nothing is left to change."""
        if self._provider.is_groq:
            return False
        said = str(error)
        if "max_completion_tokens" in said and self._token_param == "max_tokens":
            self._token_param = "max_completion_tokens"  # the newer name of the same limit
            return True
        if "temperature" in said and self._send_temperature:
            self._send_temperature = False
            return True
        return False

    @property
    def preferred_model(self) -> str:
        """The model tried first; the rest of the pool is failover."""
        return self._models[0]


def _token_budget(model_name: str, prompt_chars: int) -> int:
    """Output token cap (``max_tokens``) for *model_name* and a prompt of *prompt_chars*.

    gpt-oss gets up to 6,000 so long pages aren't cut off, reduced so that
    the estimated prompt plus the cap stays under the 8,000 TPM limit: with
    a 3,939-token prompt, max_tokens=6000 was rejected with a 413 about one
    call in three, while 3,500-3,900 always went through. A 413 fails over
    to gpt-oss-20b, which on a job board page returned 1 of 22 jobs.
    """
    if "qwen" in model_name:
        return 800
    prompt_tokens = int(prompt_chars / CHARS_PER_TOKEN)
    room = TPM_LIMIT - prompt_tokens - 200  # margin for message overhead
    return max(MIN_TOKEN_BUDGET, min(GPT_OSS_TOKEN_BUDGET, room))


def build_response_schema(fields: dict[str, str], expect_list: bool = True) -> dict:
    """JSON schema for records with *fields* (``{name: type}``), a list of them by default."""
    record = {
        "type": "object",
        "properties": {name: {"type": [_JSON_TYPES.get(kind, "string"), "null"]} for name, kind in fields.items()},
        "required": list(fields),
        # The parser only knows fields written as "name (type)"; others the
        # user asked for (e.g. "size (S, M or L)") must still be allowed.
        "additionalProperties": True,
    }
    if not expect_list:
        return record
    return {
        "type": "object",
        "properties": {LIST_KEY: {"type": "array", "items": record}},
        "required": [LIST_KEY],
        "additionalProperties": False,
    }


def schema_is_list(schema: dict) -> bool:
    return LIST_KEY in schema.get("properties", {})


_LIST_PREFIX_RE = re.compile(r'^\s*\{\s*"%s"\s*:\s*' % LIST_KEY)


def _unwrap_list(content: str) -> str:
    """Turn ``{"items": [...]}`` into ``[...]``.

    A reply cut off by the token limit isn't valid JSON, so only the wrapper's
    opening is removed; the validator's repair then keeps the complete items.
    """
    try:
        value = json.loads(content)
    except json.JSONDecodeError:
        return _LIST_PREFIX_RE.sub("", content, count=1)
    if isinstance(value, dict) and isinstance(value.get(LIST_KEY), list):
        return json.dumps(value[LIST_KEY], ensure_ascii=False, separators=(",", ":"))
    return content


def _model_options(model_name: str) -> dict:
    """Extra request options for models that need them.

    gpt-oss reasons before answering, and those hidden tokens count against
    ``max_tokens``. Extraction needs little reasoning: on a 30-story Hacker
    News page the default effort spent 1,822 of 3,327 output tokens
    reasoning (close to cutting off the JSON); "low" spent 50 with the same
    result.
    """
    if model_name.startswith("openai/gpt-oss"):
        return {"reasoning_effort": "low"}
    return {}


# Model ids and account ids never reach the UI ("model `openai/gpt-oss-120b`
# in organization `org_...`" is in Groq's rate-limit messages).
_MODEL_ID_RE = re.compile(r"`?\b(?:openai/|qwen/|meta-llama/)?(?:gpt-oss|qwen|llama)\b[\w.\-/]*`?", re.IGNORECASE)
_ORG_RE = re.compile(r"\s*in organization `?org_\w+`?", re.IGNORECASE)


def hide_names(message: str) -> str:
    """*message* without model names or account ids."""
    for name in os.environ.get("MARKPULL_AI_MODELS", "").split(","):
        if name.strip():
            message = re.sub(rf"(?<![\w-]){re.escape(name.strip())}(?![\w-])", "the AI model", message)
    return _MODEL_ID_RE.sub("the AI model", _ORG_RE.sub("", message))


def error_kind(error: Exception) -> str | None:
    """What went wrong with the AI service, or None when *error* didn't come from it.

    ``credit``, ``limit``, ``key``, ``setup`` (an unknown model or address),
    ``connection`` or ``other``.
    """
    if not isinstance(error, groq.APIError):
        return None
    status = getattr(error, "status_code", None)
    if status == 402 or _error_code(error) == "insufficient_quota":
        return "credit"
    if status in (413, 429):
        return "limit"
    if status in (401, 403):
        return "key"
    if status == 404 or _error_code(error) in MODEL_ERROR_CODES:
        return "setup"
    if isinstance(error, groq.APIConnectionError):
        return "connection"
    return "other"


def key_setting() -> str:
    """The .env setting that holds the server's key."""
    return "MARKPULL_AI_KEY" if os.environ.get("MARKPULL_AI_URL", "").strip() else "GROQ_API_KEY"


def server_keys() -> list[str]:
    """The .env settings that hold a key right now."""
    return [name for name in ("GROQ_API_KEY", "MARKPULL_AI_KEY") if os.environ.get(name, "").strip()]


def _error_code(error: groq.APIError) -> str:
    """Return the API error code (e.g. ``model_not_found``) if the body has one."""
    body = error.body[0] if isinstance(error.body, list) and error.body else error.body  # Gemini sends a list
    body = body if isinstance(body, dict) else {}
    inner = body.get("error") if isinstance(body.get("error"), dict) else body
    return str(inner.get("code") or "")


def _retry_after(error: groq.APIError) -> float | None:
    """Seconds until a rate limit clears: the retry-after header, else "try again in 7.5s"."""
    response = getattr(error, "response", None)
    header = response.headers.get("retry-after") if response is not None else None
    try:
        if header is not None:
            return float(header)
    except ValueError:
        pass
    match = re.search(r"try again in (?:(\d+)m)?([\d.]+)(ms|s)", str(error))
    if not match:
        return None
    minutes, value, unit = match.groups()
    seconds = float(value) / 1000 if unit == "ms" else float(value)
    return seconds + 60 * int(minutes or 0)


def _too_large_for_tpm(error: groq.APIError) -> bool:
    """A 413 "request too large ... tokens per minute": prompt + max_tokens over the limit."""
    return getattr(error, "status_code", None) == 413 and _error_code(error) == "rate_limit_exceeded"


def _tpm_overshoot(error: groq.APIError) -> int | None:
    """How many tokens over the limit a 413 says the request was ("Limit 8000, Requested 9500"), if it says."""
    body = error.body if isinstance(error.body, dict) else {}
    inner = body.get("error") if isinstance(body.get("error"), dict) else body
    match = re.search(r"Limit (\d+), Requested (\d+)", f"{inner.get('message', '')} {error}")
    if not match:
        return None
    return max(0, int(match.group(2)) - int(match.group(1)))


def _smaller_budget(budget: int, error: groq.APIError) -> int:
    """The output cap to retry with after a 413: cut by a share, or by the reported overshoot if that is more.

    Groq counts less than the whole cap toward "Requested" (the same prompt read
    14172, 14468 and 14506 at caps of 100, 1000 and 3000), so cutting only by the
    overshoot can fall short; the share keeps each step meaningful.
    """
    smaller = int(budget * SHRINK_FACTOR)
    over = _tpm_overshoot(error)
    if over:
        smaller = min(smaller, budget - over - SHRINK_MARGIN)
    return max(MIN_TOKEN_BUDGET, smaller)


def _should_failover(error: groq.APIError) -> bool:
    """Decide whether another model might succeed where this one failed.

    Rate limits, oversized requests, server errors and network problems are
    specific to one model or moment, so the next model is worth trying. A bad
    API key or a malformed request fails the same way on every model, except
    when the problem is this model itself (missing or decommissioned; some
    services say so with a bare 404).
    """
    if isinstance(error, (groq.AuthenticationError, groq.PermissionDeniedError)):
        return False
    if isinstance(error, (groq.BadRequestError, groq.UnprocessableEntityError)):
        return _error_code(error) in MODEL_ERROR_CODES
    return True
