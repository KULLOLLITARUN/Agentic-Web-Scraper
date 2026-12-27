import asyncio
from types import SimpleNamespace

import groq
import httpx
import pytest

from scraper import brain as brain_module
from scraper.brain import MODELS, Brain


def api_error(cls, status, code=None, message="boom"):
    request = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")
    response = httpx.Response(status, request=request)
    body = {"error": {"message": message, "code": code}} if code else None
    return cls(message, response=response, body=body)


def reply(text, finish_reason="stop"):
    choice = SimpleNamespace(message=SimpleNamespace(content=text), finish_reason=finish_reason)
    return SimpleNamespace(choices=[choice])


class FakeCompletions:
    """Plays back one outcome per call (an exception to raise, or reply text)."""

    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.models = []

    async def create(self, model, **_):
        self.models.append(model)
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        if isinstance(outcome, tuple):
            return reply(*outcome)
        return reply(outcome)

    async def post(self, path, *, body, cast_to):
        assert path == "/chat/completions"
        return await self.create(**body)


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    async def instant(_):
        return None

    monkeypatch.setattr(brain_module.asyncio, "sleep", instant)


def make_brain(outcomes, **kwargs):
    b = Brain(api_key="test-key", **kwargs)
    fake = FakeCompletions(outcomes)
    b._client = fake
    return b, fake


def extract(b):
    return asyncio.run(b.extract(cleaned_text="page text", schema_description="title (string)"))


def test_default_model_order():
    assert Brain(api_key="k")._models == MODELS


def test_preferred_model_goes_first_without_duplicates():
    b = Brain(api_key="k", model=MODELS[-1])
    assert b._models[0] == MODELS[-1]
    assert sorted(b._models) == sorted(MODELS)


def test_missing_api_key_raises(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    with pytest.raises(ValueError, match="GROQ_API_KEY"):
        Brain()


def test_prompt_has_no_item_cap():
    b, fake = make_brain(["[]"])
    captured = {}
    original = fake.create

    async def spy(**kw):
        captured.update(kw)
        return await original(**kw)

    fake.create = spy
    extract(b)

    prompt = captured["messages"][1]["content"]
    assert "EVERY matching item" in prompt
    assert "up to 15" not in prompt
    # Without this, gpt-oss skipped look-alike job listings (5-22 of 22 found).
    assert "look alike" in prompt


@pytest.mark.parametrize(
    "error",
    [
        api_error(groq.RateLimitError, 429),
        api_error(groq.InternalServerError, 503),
        api_error(groq.APIStatusError, 413),
        api_error(groq.NotFoundError, 404, code="model_not_found"),
        api_error(groq.BadRequestError, 400, code="model_decommissioned"),
    ],
)
def test_fails_over_on_model_specific_errors(error):
    b, fake = make_brain([error, '[{"title": "ok"}]'])

    assert extract(b) == '[{"title": "ok"}]'
    assert fake.models == MODELS[:2]


@pytest.mark.parametrize(
    "error",
    [
        api_error(groq.AuthenticationError, 401),
        api_error(groq.PermissionDeniedError, 403),
        api_error(groq.BadRequestError, 400, code="invalid_request"),
    ],
)
def test_raises_immediately_on_errors_every_model_would_hit(error):
    b, fake = make_brain([error, '[{"title": "unreached"}]'])

    with pytest.raises(type(error)):
        extract(b)
    assert fake.models == MODELS[:1]


def test_empty_reply_fails_over():
    b, fake = make_brain(["", '[{"title": "ok"}]'])

    assert extract(b) == '[{"title": "ok"}]'
    assert fake.models == MODELS[:2]


def test_raises_last_error_when_every_model_fails():
    errors = [api_error(groq.RateLimitError, 429) for _ in MODELS]
    b, _ = make_brain(errors)

    with pytest.raises(groq.RateLimitError):
        extract(b)


@pytest.mark.parametrize(
    "model, expected",
    [
        ("openai/gpt-oss-120b", {"reasoning_effort": "low"}),
        ("openai/gpt-oss-20b", {"reasoning_effort": "low"}),
        ("qwen/qwen3.8-27b", {}),
    ],
)
def test_reasoning_effort_only_sent_to_gpt_oss(model, expected):
    b, fake = make_brain(["[]"], model=model)
    captured = {}
    original = fake.create

    async def spy(**kw):
        captured.update(kw)
        return await original(**kw)

    fake.create = spy
    extract(b)

    assert {k: v for k, v in captured.items() if k == "reasoning_effort"} == expected


@pytest.mark.parametrize(
    "model, budget",
    [("openai/gpt-oss-120b", brain_module.GPT_OSS_TOKEN_BUDGET), ("qwen/qwen3.8-27b", 800)],
)
def test_token_budget_per_model(model, budget):
    b, fake = make_brain(["[]"], model=model)
    captured = {}
    original = fake.create

    async def spy(**kw):
        captured.update(kw)
        return await original(**kw)

    fake.create = spy
    extract(b)

    assert captured["max_tokens"] == budget


def test_token_budget_shrinks_so_prompt_plus_output_fits_tpm():
    from scraper.brain import CHARS_PER_TOKEN, MIN_TOKEN_BUDGET, TPM_LIMIT, _token_budget

    short = _token_budget("openai/gpt-oss-120b", 3_000)
    page = _token_budget("openai/gpt-oss-120b", 14_500)  # 12k-char page + prompt text
    huge = _token_budget("openai/gpt-oss-120b", 100_000)

    assert short == brain_module.GPT_OSS_TOKEN_BUDGET
    assert 3_000 < page < 4_000
    assert 14_500 / CHARS_PER_TOKEN + page <= TPM_LIMIT
    assert huge == MIN_TOKEN_BUDGET


def test_truncated_set_when_reply_hits_length_limit():
    b, _ = make_brain([('[{"title": "a"}, {"ti', "length"), "[]"])

    extract(b)
    assert b.truncated is True

    extract(b)
    assert b.truncated is False


def test_model_used_records_which_model_answered():
    b, _ = make_brain([api_error(groq.RateLimitError, 429), "[]"])

    extract(b)

    assert b.preferred_model == MODELS[0]
    assert b.model_used == MODELS[1]


def test_prompt_says_which_part_of_a_long_page():
    b, fake = make_brain(["[]", "[]"])
    prompts = []
    original = fake.create

    async def spy(**kw):
        prompts.append(kw["messages"][1]["content"])
        return await original(**kw)

    fake.create = spy
    asyncio.run(b.extract(cleaned_text="t", schema_description="title (string)", part=(2, 3)))
    extract(b)

    assert "part 2 of 3" in prompts[0]
    assert "part " not in prompts[1].lower().split("## website text")[1]


def budgets_spy(fake):
    budgets = []
    original = fake.create

    async def spy(**kw):
        budgets.append((kw["model"], kw["max_tokens"]))
        return await original(**kw)

    fake.create = spy
    return budgets


def test_tpm_413_retries_same_model_with_smaller_budget():
    too_large = api_error(groq.APIStatusError, 413, code="rate_limit_exceeded")
    b, fake = make_brain([too_large, "[]"])
    budgets = budgets_spy(fake)

    assert extract(b) == "[]"
    (m1, first), (m2, second) = budgets
    assert m1 == m2 == MODELS[0]
    assert second < first
    assert b.model_used == MODELS[0]


def test_a_second_tpm_413_is_retried_on_the_same_model_with_a_smaller_budget():
    too_large = api_error(groq.APIStatusError, 413, code="rate_limit_exceeded")
    b, fake = make_brain([too_large, too_large, "[]"])
    budgets = budgets_spy(fake)

    assert extract(b) == "[]"

    assert [m for m, _ in budgets] == [MODELS[0]] * 3
    sizes = [size for _, size in budgets]
    assert sizes[0] > sizes[1] > sizes[2]
    assert b.model_used == MODELS[0]


def test_tpm_413_fails_over_once_the_retries_are_used_up():
    too_large = api_error(groq.APIStatusError, 413, code="rate_limit_exceeded")
    tries = brain_module.MAX_SHRINKS + 1
    b, fake = make_brain([too_large] * tries + ["[]"])
    budgets = budgets_spy(fake)

    extract(b)

    assert [m for m, _ in budgets] == [MODELS[0]] * tries + [MODELS[1]]
    assert b.model_used == MODELS[1]


def test_413_at_the_minimum_budget_means_the_text_is_too_large_and_no_other_model_is_tried():
    # The first 413 says the request is 5,000 over, so the cap drops straight to the
    # minimum; refused again there, the text itself is the problem.
    b, fake = make_brain([too_large_by(8000, 13000), too_large_by(8000, 8500), "[]"])
    budgets = budgets_spy(fake)

    with pytest.raises(brain_module.InputTooLargeError):
        extract(b)

    assert budgets == [(MODELS[0], budgets[0][1]), (MODELS[0], brain_module.MIN_TOKEN_BUDGET)]
    assert fake.outcomes == ["[]"]  # nothing was asked of another model


def test_input_too_large_error_is_plain_words():
    b, _ = make_brain([too_large_by(8000, 13000), too_large_by(8000, 8500)])

    with pytest.raises(brain_module.InputTooLargeError) as caught:
        extract(b)

    message = str(caught.value)
    assert "gpt-oss" not in message and "org_" not in message and "Groq" not in message


def too_large_by(limit, requested):
    message = (
        "Request too large for model `x` in organization `org_1` service tier `on_demand` "
        f"on tokens per minute (TPM): Limit {limit}, Requested {requested}, please reduce your message size."
    )
    return api_error(groq.APIStatusError, 413, code="rate_limit_exceeded", message=message)


def test_413_cuts_the_budget_by_the_reported_overshoot_when_that_is_more_than_the_share():
    # 6000-token cap, over by 4000: a 40% cut (to 3600) would still be over.
    error = too_large_by(8000, 12000)
    assert brain_module._smaller_budget(6000, error) == 1900
    assert brain_module._smaller_budget(6000, error) < int(6000 * brain_module.SHRINK_FACTOR)


def test_413_cuts_by_the_share_when_the_overshoot_is_small_or_unknown():
    assert brain_module._smaller_budget(6000, too_large_by(8000, 8050)) == int(6000 * brain_module.SHRINK_FACTOR)
    plain = api_error(groq.APIStatusError, 413, code="rate_limit_exceeded")
    assert brain_module._smaller_budget(6000, plain) == int(6000 * brain_module.SHRINK_FACTOR)
    assert brain_module._tpm_overshoot(plain) is None


def test_413_budget_never_goes_below_the_minimum():
    assert brain_module._smaller_budget(1500, too_large_by(8000, 20000)) == brain_module.MIN_TOKEN_BUDGET


def test_rate_limit_wait_still_works_after_a_413_retry():
    too_large = api_error(groq.APIStatusError, 413, code="rate_limit_exceeded")
    b, fake = make_brain([too_large, rate_limited(), "[]"])

    assert extract(b) == "[]"

    assert fake.models == [MODELS[0]] * 3
    assert b.model_used == MODELS[0]


def rate_limited(message="Rate limit reached. Please try again in 7.5s.", retry_after=None):
    request = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")
    headers = {"retry-after": retry_after} if retry_after else {}
    response = httpx.Response(429, request=request, headers=headers)
    return groq.RateLimitError(message, response=response, body=None)


def test_short_rate_limit_is_waited_out_on_the_same_model():
    b, fake = make_brain([rate_limited(), "[]"])

    extract(b)

    assert fake.models == [MODELS[0], MODELS[0]]
    assert b.model_used == MODELS[0]


def test_long_rate_limit_fails_over():
    b, fake = make_brain([rate_limited("Please try again in 12m3.5s."), "[]"])

    extract(b)

    assert fake.models == [MODELS[0], MODELS[1]]


def test_retry_after_reads_header_then_message():
    assert brain_module._retry_after(rate_limited(retry_after="4")) == 4.0
    assert brain_module._retry_after(rate_limited("try again in 640ms")) == 0.64
    assert brain_module._retry_after(rate_limited("try again in 1m2s")) == 62.0
    assert brain_module._retry_after(rate_limited("no hint")) is None


# ── JSON schema output ───────────────────────────────────────────────────────

FIELDS = {"title": "string", "price": "float", "in_stock": "bool", "tags": "list"}


def spy_on(fake):
    """Record every request's keyword arguments."""
    calls = []
    original = fake.create

    async def spy(**kw):
        calls.append(kw)
        return await original(**kw)

    fake.create = spy
    return calls


def extract_typed(b, expect_list=True):
    return asyncio.run(
        b.extract(cleaned_text="page text", schema_description="x", fields=FIELDS, expect_list=expect_list)
    )


def test_schema_has_every_field_nullable_and_wraps_a_list():
    schema = brain_module.build_response_schema(FIELDS)
    record = schema["properties"]["items"]["items"]

    assert schema["required"] == ["items"]
    assert record["required"] == list(FIELDS)
    assert record["additionalProperties"] is True  # fields the parser could not read stay allowed
    assert record["properties"]["price"] == {"type": ["number", "null"]}
    assert record["properties"]["in_stock"] == {"type": ["boolean", "null"]}
    assert record["properties"]["tags"] == {"type": ["array", "null"]}


def test_a_whole_number_field_leaves_room_for_decimals():
    # Held to "integer" the model can only cut 51.77 to 51, and no check can see it.
    record = brain_module.build_response_schema({"price": "int"}, expect_list=False)

    assert record["properties"]["price"] == {"type": ["number", "null"]}


def test_the_prompt_asks_to_keep_decimals():
    b, fake = make_brain(["[]"])
    calls = spy_on(fake)
    extract_typed(b)

    assert "51.77 stays 51.77" in calls[0]["messages"][-1]["content"]


def test_single_record_schema_is_not_wrapped():
    schema = brain_module.build_response_schema(FIELDS, expect_list=False)

    assert schema["required"] == list(FIELDS)


def test_gpt_oss_gets_the_schema_and_the_list_is_unwrapped():
    b, fake = make_brain(['{"items":[{"title":"A","price":1.5,"in_stock":true,"tags":[]}]}'])
    calls = spy_on(fake)

    result = extract_typed(b)

    assert calls[0]["response_format"]["type"] == "json_schema"
    assert calls[0]["response_format"]["json_schema"]["schema"]["required"] == ["items"]
    assert result == '[{"title":"A","price":1.5,"in_stock":true,"tags":[]}]'


def test_single_record_reply_is_returned_as_is():
    reply_text = '{"title":"A","price":1.5,"in_stock":true,"tags":[]}'
    b, _ = make_brain([reply_text])

    assert extract_typed(b, expect_list=False) == reply_text


def test_no_schema_without_typed_fields():
    b, fake = make_brain(["[]"])
    calls = spy_on(fake)

    extract(b)

    assert "response_format" not in calls[0]


def test_no_schema_for_models_that_do_not_support_it():
    b, fake = make_brain(["[]"], model="qwen/qwen3.8-27b")
    calls = spy_on(fake)

    result = extract_typed(b)

    assert "response_format" not in calls[0]
    assert result == "[]"


def refusal(code="json_validate_failed"):
    return api_error(groq.BadRequestError, 400, code)


def test_a_passing_refusal_is_retried_with_the_schema():
    b, fake = make_brain([refusal(), '{"items":[{"title":"A"}]}'])
    calls = spy_on(fake)

    result = extract_typed(b)

    assert [c["model"] for c in calls] == [MODELS[0], MODELS[0]]
    assert all("response_format" in c for c in calls)
    assert result == '[{"title":"A"}]'


def test_two_refusals_in_a_row_fall_back_to_no_schema_on_the_same_model():
    b, fake = make_brain([refusal(), refusal(), '[{"title":"A"}]'])
    calls = spy_on(fake)

    result = extract_typed(b)

    assert [c["model"] for c in calls] == [MODELS[0]] * 3
    assert ["response_format" in c for c in calls] == [True, True, False]
    assert result == '[{"title":"A"}]'


def test_a_different_refusal_skips_the_retry_and_drops_the_schema():
    b, fake = make_brain([refusal("invalid_request_error"), '[{"title":"A"}]'])
    calls = spy_on(fake)

    result = extract_typed(b)

    assert ["response_format" in c for c in calls] == [True, False]
    assert result == '[{"title":"A"}]'


def test_a_model_error_is_not_retried_and_fails_over():
    b, fake = make_brain([refusal("model_not_found"), '{"items":[{"title":"A"}]}'])
    calls = spy_on(fake)

    result = extract_typed(b)

    assert [c["model"] for c in calls] == [MODELS[0], MODELS[1]]
    assert result == '[{"title":"A"}]'


def test_a_request_without_a_schema_is_never_retried_for_a_refusal():
    b, fake = make_brain([refusal()])
    calls = spy_on(fake)

    with pytest.raises(groq.BadRequestError):
        extract(b)
    assert len(calls) == 1


def test_bad_request_without_a_schema_still_raises():
    b, _ = make_brain([api_error(groq.BadRequestError, 400, "json_validate_failed")])

    with pytest.raises(groq.BadRequestError):
        extract(b)


def test_cut_off_schema_reply_keeps_its_complete_items():
    cut = '{"items":[{"title":"A","price":1,"in_stock":true,"tags":[]},{"title":"B","pri'
    b, _ = make_brain([(cut, "length")])

    result = extract_typed(b)

    assert result.startswith('[{"title":"A"')
    assert b.truncated is True
