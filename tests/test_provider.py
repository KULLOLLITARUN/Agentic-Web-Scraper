"""Another AI service instead of Groq: the settings, and whole requests to a pretend one."""

import asyncio
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import groq
import pytest

from api import main as api_main
from scraper import brain as brain_module
from scraper.brain import GROQ_URL, MODELS, Brain, InputTooLargeError, provider

FIELDS = {"title": "string"}
ANSWER = '[{"title":"A"}]'


class PretendService:
    """Answers each request with the next of ``answers``: (status, body), or text for a normal reply."""

    def __init__(self):
        self.answers = []
        self.requests = []  # (path, key, body)
        service = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                service.requests.append((self.path, self.headers.get("Authorization"), body))
                answer = service.answers.pop(0)
                if isinstance(answer, str):
                    answer = (200, {"choices": [{"message": {"content": answer}, "finish_reason": "stop"}]})
                status, content = answer
                raw = (content if isinstance(content, str) else json.dumps(content)).encode()
                self.send_response(status)
                self.send_header("Content-Type", "text/html" if isinstance(content, str) else "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def log_message(self, *_):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/v1"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    @property
    def bodies(self):
        return [body for _, _, body in self.requests]


@pytest.fixture
def service(monkeypatch):
    pretend = PretendService()
    monkeypatch.setenv("MARKPULL_AI_URL", pretend.url)
    monkeypatch.setenv("MARKPULL_AI_KEY", "other-key")
    monkeypatch.setenv("MARKPULL_AI_MODELS", "big-model, small-model")
    monkeypatch.setenv("GROQ_API_KEY", "groq-key")
    yield pretend
    pretend.server.shutdown()
    pretend.server.server_close()


def ask(brain=None, fields=FIELDS):
    return asyncio.run((brain or Brain()).extract(cleaned_text="text", schema_description="title (string)", fields=fields))


def refused(message, code=None, status=400):
    return status, {"error": {"message": message, "code": code}}


# ── Settings ─────────────────────────────────────────────────────────────────
def test_groq_is_the_default(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "groq-key")
    service = provider()

    assert (service.url, service.key, service.models, service.is_groq) == (GROQ_URL, "groq-key", tuple(MODELS), True)


def test_other_groq_models_can_be_named(monkeypatch):
    monkeypatch.setenv("MARKPULL_AI_MODELS", "new-model")

    assert Brain(api_key="k")._models == ["new-model"]


@pytest.mark.parametrize("settings, says", [
    ({"KEY": "k"}, "MARKPULL_AI_URL"),
    ({"URL": "https://api.example/v1"}, "MARKPULL_AI_MODELS"),
    ({"URL": "api.example/v1", "MODELS": "m"}, "full address"),
    ({"URL": "https://api.example/v1", "MODELS": "m", "MAX_TOKENS": "lots"}, "MARKPULL_AI_MAX_TOKENS"),
])
def test_half_done_settings_say_what_is_missing(monkeypatch, settings, says):
    for name, value in settings.items():
        monkeypatch.setenv(f"MARKPULL_AI_{name}", value)

    with pytest.raises(ValueError, match=says):
        Brain(api_key="k")


def test_choices_pick_a_model_by_its_place(service):
    assert Brain(model="best")._models == ["big-model", "small-model"]
    assert Brain(model="fast")._models == ["small-model", "big-model"]
    assert Brain(model="other")._models == ["big-model", "small-model"]  # there is no third
    assert Brain(model="my-model")._models == ["my-model", "big-model", "small-model"]


def test_choices_with_groq():
    assert Brain(api_key="k", model="fast")._models[0] == MODELS[1]
    assert Brain(api_key="k", model="other")._models[0] == MODELS[2]


# ── Requests ─────────────────────────────────────────────────────────────────
def test_a_request_goes_to_the_other_service_with_its_own_key(service):
    service.answers = ['{"items":[{"title":"A"}]}']

    assert ask() == ANSWER
    path, key, body = service.requests[0]
    assert (path, key) == ("/v1/chat/completions", "Bearer other-key")
    assert body["model"] == "big-model"
    assert body["max_tokens"] == brain_module.OTHER_MAX_TOKENS
    assert body["response_format"]["type"] == "json_schema"
    assert "reasoning_effort" not in body


def test_the_full_request_address_works_too(service, monkeypatch):
    monkeypatch.setenv("MARKPULL_AI_URL", service.url + "/chat/completions/")
    service.answers = [ANSWER]

    ask()
    assert service.requests[0][0] == "/v1/chat/completions"


def test_a_service_without_a_key_never_gets_the_groq_key(service, monkeypatch):
    monkeypatch.delenv("MARKPULL_AI_KEY")
    service.answers = [ANSWER]

    ask()
    assert "groq-key" not in service.requests[0][1]


def test_a_refused_schema_is_left_out_from_then_on(service):
    service.answers = [refused("response_format is not supported"), ANSWER, ANSWER]
    brain = Brain()

    assert ask(brain) == ANSWER
    assert ask(brain) == ANSWER
    assert ["response_format" in body for body in service.bodies] == [True, False, False]


def test_refused_options_are_changed_and_the_schema_kept(service):
    service.answers = [
        refused("Unsupported parameter: 'max_tokens'. Use 'max_completion_tokens' instead."),
        refused("Unsupported value: 'temperature' does not support 0.3."),
        ANSWER,
    ]

    assert ask() == ANSWER
    last = service.bodies[-1]
    assert last["max_completion_tokens"] == brain_module.OTHER_MAX_TOKENS
    assert "max_tokens" not in last and "temperature" not in last and "response_format" in last


@pytest.mark.parametrize("text", [
    "<think>The page lists\none book.</think>\n" + ANSWER,
    "```json\n" + ANSWER + "\n```",
    '```json\n{"items":[{"title":"A"}]}\n```',
])
def test_thinking_and_code_blocks_around_the_answer_are_removed(service, text):
    service.answers = [text]

    assert ask() == ANSWER


def test_an_unknown_model_fails_over(service):
    service.answers = [refused("model not found", status=404), ANSWER]
    brain = Brain()

    ask(brain)
    assert brain.model_used == "small-model"


def test_text_too_long_for_the_model_is_reported_so_it_can_be_split(service):
    service.answers = [refused("too long", "context_length_exceeded")]

    with pytest.raises(InputTooLargeError):
        ask()


@pytest.mark.parametrize("answer", [(200, "<html>Welcome</html>"), (200, {"error": {"message": "busy"}})])
def test_an_answer_that_is_not_a_reply_is_explained(service, answer):
    service.answers = [answer, answer]

    with pytest.raises(RuntimeError, match="MARKPULL_AI_URL"):
        ask()


# ── Messages ─────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("answer, says", [
    (refused("bad key", status=401), "Check MARKPULL_AI_KEY in .env"),
    (refused("no money", status=402), "out of credit"),
    (refused("no such model", status=404), "MARKPULL_AI_MODELS"),
    ((400, [{"error": {"message": "big-model wants something else"}}]), "the AI model wants something else"),
])
def test_errors_are_explained_in_plain_words(service, answer, says):
    service.answers = [answer] * 2

    with pytest.raises(groq.APIError) as caught:
        ask(fields=None)
    message = api_main.public_error(caught.value)
    assert says in message and "big-model" not in message


def test_a_visitor_of_a_public_server_sees_no_settings_or_details(service, monkeypatch):
    monkeypatch.setenv("MARKPULL_PUBLIC", "1")
    for answer in (refused("no such model", status=404), refused("odd detail")):
        service.answers = [answer] * 2
        with pytest.raises(groq.APIError) as caught:
            ask(fields=None)
        message = api_main.public_error(caught.value)
        assert "MARKPULL" not in message and "detail" not in message
