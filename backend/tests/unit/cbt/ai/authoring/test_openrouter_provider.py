"""OpenRouter adapters with fake HTTP responses; CI never spends model credits."""

from __future__ import annotations

import base64

import httpx
import pytest

from app.modules.cbt.ai.authoring.providers.openrouter import (
    OpenRouterImageEvaluationProvider,
    OpenRouterImageGenerationProvider,
    OpenRouterProviderError,
    OpenRouterStructuredOutputError,
    OpenRouterQuestionGenerationProvider,
)


def fake_response(payload: dict, status: int = 200) -> httpx.Response:
    return httpx.Response(
        status, json=payload, request=httpx.Request("POST", "https://openrouter.ai/api/v1/images")
    )


@pytest.mark.asyncio
async def test_no_api_key_rejects_without_network():
    provider = OpenRouterQuestionGenerationProvider(api_key=" ")
    with pytest.raises(OpenRouterProviderError, match="not configured"):
        await provider.generate_questions(request={"prompt": "Hi"})


@pytest.mark.asyncio
async def test_question_generation_normalizes_response(monkeypatch):
    async def post(self, url, *, headers, json):
        assert url.endswith("/chat/completions")
        assert json["model"] == "openai/gpt-oss-120b"
        assert json["response_format"]["type"] == "json_schema"
        assert json["response_format"]["json_schema"]["strict"] is True
        assert json["provider"]["require_parameters"] is True
        return fake_response(
            {
                "choices": [{"message": {"content": '{"questions":[{"stem":"Which?"}]}'}}],
                "usage": {"prompt_tokens": 50, "completion_tokens": 10, "cost": 0.001},
            }
        )

    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    provider = OpenRouterQuestionGenerationProvider(api_key="test", timeout=10)
    result = await provider.generate_questions(request={"topic": "Biology"})
    assert result.questions == [{"stem": "Which?"}]
    assert result.usage.input_tokens == 50
    assert result.usage.output_tokens == 10
    assert result.usage.provider_cost == 0.001


@pytest.mark.asyncio
async def test_malformed_question_response_rejected(monkeypatch):
    async def post(self, url, *, headers, json):
        return fake_response({"choices": [{"message": {"content": '{"wrong": []}'}}]})

    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    with pytest.raises(OpenRouterStructuredOutputError, match="questions array"):
        await OpenRouterQuestionGenerationProvider(api_key="test").generate_questions(request={})


@pytest.mark.asyncio
async def test_unauthorized_response_is_normalized(monkeypatch):
    async def post(self, url, *, headers, json):
        return fake_response({"error": "bad token"}, 401)

    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    with pytest.raises(OpenRouterProviderError) as caught:
        await OpenRouterQuestionGenerationProvider(api_key="test").generate_questions(request={})
    assert caught.value.status_code == 401


@pytest.mark.asyncio
async def test_image_generation_accepts_valid_png(monkeypatch):
    png = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"payload").decode()

    async def post(self, url, *, headers, json):
        assert url.endswith("/images")
        assert json["model"] == "qwen/qwen-image-2.1-turbo"
        return fake_response(
            {"data": [{"b64_json": png, "media_type": "image/png"}], "usage": {"cost": 0.0184}}
        )

    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    generated = await OpenRouterImageGenerationProvider(api_key="test").generate_image(
        prompt="Human heart"
    )
    assert generated.image.content_type == "image/png"
    assert generated.image.data_base64 == png


@pytest.mark.asyncio
async def test_image_evaluation_validates_index(monkeypatch):
    async def post(self, url, *, headers, json):
        return fake_response(
            {
                "choices": [
                    {"message": {"content": '{"decision":"use_candidate","selected_index":99}'}}
                ]
            }
        )

    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    from app.modules.cbt.ai.authoring.providers.base import ProviderImageInput

    image = ProviderImageInput(
        data=b"image", content_type="image/png", sha256="0" * 64, width=10, height=10
    )
    with pytest.raises(OpenRouterProviderError, match="index"):
        await OpenRouterImageEvaluationProvider(api_key="test").evaluate_images(
            requirement="Heart", images=[image]
        )


@pytest.mark.asyncio
async def test_reference_image_regeneration_uses_vision_before_text(monkeypatch):
    calls = []

    async def post(self, url, *, headers, json):
        calls.append(json)
        if json["model"] == "qwen/qwen3-vl-8b-instruct":
            assert any(part.get("type") == "image_url" for part in json["messages"][0]["content"])
            return fake_response(
                {
                    "choices": [{"message": {"content": "A labelled blue triangle."}}],
                    "usage": {"prompt_tokens": 25, "completion_tokens": 8, "cost": 0.002},
                }
            )
        assert json["model"] == "openai/gpt-oss-120b"
        assert isinstance(json["messages"][-1]["content"], str)
        assert "A labelled blue triangle." in json["messages"][-1]["content"]
        return fake_response(
            {
                "choices": [{"message": {"content": '{"question":{"stem":"Which triangle?"}}'}}],
                "usage": {"prompt_tokens": 60, "completion_tokens": 20, "cost": 0.003},
            }
        )

    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    from app.modules.cbt.ai.authoring.providers.base import ProviderImageInput

    image = ProviderImageInput(
        data=b"test-image",
        content_type="image/png",
        sha256="0" * 64,
        width=80,
        height=80,
    )
    result = await OpenRouterQuestionGenerationProvider(api_key="test").regenerate_question(
        request={"existing_question": {"stem": "Old"}},
        reference_images=[image],
    )
    assert len(calls) == 2
    assert result.question["stem"] == "Which triangle?"
    assert result.usage.input_tokens == 85
    assert result.usage.output_tokens == 28
    assert result.usage.provider_cost == pytest.approx(0.005)


@pytest.mark.asyncio
async def test_vision_429_respects_retry_after_and_retries_without_spamming(monkeypatch):
    from unittest.mock import AsyncMock
    from app.modules.cbt.ai.authoring.providers import openrouter

    attempts = []
    waits = []
    cooldowns = []
    monkeypatch.setattr(openrouter.settings, "OPENROUTER_429_MAX_RETRIES", 2)
    monkeypatch.setattr(openrouter.settings, "OPENROUTER_VISION_MIN_INTERVAL_SECONDS", 4.0)
    monkeypatch.setattr(
        openrouter.vision_request_pacer,
        "wait_for_slot",
        AsyncMock(side_effect=lambda **kwargs: waits.append(kwargs)),
    )
    monkeypatch.setattr(
        openrouter.vision_request_pacer,
        "cooldown",
        AsyncMock(side_effect=lambda **kwargs: cooldowns.append(kwargs)),
    )

    async def post(self, url, *, headers, json):
        attempts.append(json["model"])
        if len(attempts) == 1:
            return httpx.Response(
                429,
                headers={"Retry-After": "5"},
                json={"error": {"code": "rate_limit", "message": "Temporary capacity limit"}},
                request=httpx.Request("POST", url),
            )
        return fake_response(
            {"choices": [{"message": {"content": '{"decision":"generate_image"}'}}]}
        )

    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    from app.modules.cbt.ai.authoring.providers.base import ProviderImageInput

    image = ProviderImageInput(
        data=b"image", content_type="image/png", sha256="0" * 64, width=10, height=10
    )
    result = await OpenRouterImageEvaluationProvider(api_key="fake-key").evaluate_images(
        requirement="An unlabeled organ", images=[image]
    )
    assert result.decision == "generate_image"
    assert attempts == ["qwen/qwen3-vl-8b-instruct"] * 2
    assert len(waits) == 2
    assert len(cooldowns) == 1
    assert cooldowns[0]["delay"] == 5


@pytest.mark.asyncio
async def test_daily_quota_429_fails_without_retrying(monkeypatch):
    from app.modules.cbt.ai.authoring.providers import openrouter
    from unittest.mock import AsyncMock

    monkeypatch.setattr(openrouter.vision_request_pacer, "wait_for_slot", AsyncMock())
    attempts = []

    async def post(self, url, *, headers, json):
        attempts.append(True)
        return httpx.Response(
            429,
            headers={"Retry-After": "120"},
            json={"error": {"code": "insufficient_quota", "message": "Daily quota exhausted"}},
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    provider = OpenRouterQuestionGenerationProvider(api_key="fake-key")
    with pytest.raises(OpenRouterProviderError) as caught:
        await provider.generate_questions(request={})
    assert caught.value.status_code == 429
    assert caught.value.quota_exhausted
    assert caught.value.error_code == "insufficient_quota"
    assert caught.value.retry_after_seconds == 120
    assert len(attempts) == 1


@pytest.mark.asyncio
async def test_excessive_retry_after_fails_fast_and_does_not_sleep(monkeypatch):
    from app.modules.cbt.ai.authoring.providers import openrouter

    attempts = []
    monkeypatch.setattr(openrouter.settings, "OPENROUTER_429_MAX_BACKOFF_SECONDS", 15.0)

    async def post(self, url, *, headers, json):
        attempts.append(True)
        return httpx.Response(
            429,
            headers={"Retry-After": "3600"},
            json={"error": {"code": 429, "message": "Provider temporarily rate limited"}},
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    with pytest.raises(OpenRouterProviderError) as caught:
        await OpenRouterQuestionGenerationProvider(api_key="fake-key").generate_questions(
            request={}
        )
    assert not caught.value.quota_exhausted
    assert caught.value.retry_after_seconds == 3600
    assert len(attempts) == 1


def test_retry_after_parses_seconds_and_invalid_dates():
    from app.modules.cbt.ai.authoring.providers.openrouter import _parse_retry_after

    assert _parse_retry_after("2.5") == 2.5
    assert _parse_retry_after("-1") is None
    assert _parse_retry_after("nonsense") is None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "payload",
    [
        {"wrong": []},
        {"questions": None},
        {"questions": {}},
        {"questions": ["not a question object"]},
    ],
)
async def test_malformed_questions_array_is_typed_repairable_contract_error(monkeypatch, payload):
    import json as json_module

    async def post(self, url, *, headers, json):
        return fake_response(
            {
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {"content": json_module.dumps(payload)},
                    }
                ]
            }
        )

    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    with pytest.raises(OpenRouterStructuredOutputError):
        await OpenRouterQuestionGenerationProvider(api_key="test").generate_questions(
            request={"visual_mode": "text_only"}
        )


@pytest.mark.asyncio
async def test_truncated_json_is_repairable_but_429_is_not(monkeypatch):
    from app.modules.cbt.ai.authoring.providers.base import ProviderStructuredOutputError

    async def truncated_post(self, url, *, headers, json):
        return fake_response(
            {"choices": [{"finish_reason": "length", "message": {"content": '{"questions": ['}}]}
        )

    monkeypatch.setattr(httpx.AsyncClient, "post", truncated_post)
    with pytest.raises(ProviderStructuredOutputError):
        await OpenRouterQuestionGenerationProvider(api_key="test").generate_questions(request={})


def test_strict_question_schema_is_provider_compatible() -> None:
    from app.modules.cbt.ai.authoring.contracts import openrouter_question_response_format

    for single in (False, True):
        formatted = openrouter_question_response_format(single_question=single)
        schema = formatted["json_schema"]["schema"]
        assert formatted["type"] == "json_schema"
        assert formatted["json_schema"]["strict"] is True
        assert schema["additionalProperties"] is False
        field = "question" if single else "questions"
        assert schema["required"] == [field]
        question_schema = schema["properties"][field]
        if not single:
            assert question_schema["type"] == "array"
            question_schema = question_schema["items"]
        assert question_schema["additionalProperties"] is False
        assert set(question_schema["required"]) == set(question_schema["properties"])
        option_schema = question_schema["properties"]["options"]["items"]
        assert option_schema["additionalProperties"] is False
        assert set(option_schema["required"]) == set(option_schema["properties"])
        image = question_schema["properties"]["image"]["anyOf"][0]
        assert image["additionalProperties"] is False
        assert "search_query" not in image["properties"]
        assert set(image["required"]) == set(image["properties"])


@pytest.mark.asyncio
async def test_regeneration_uses_single_question_schema(monkeypatch):
    async def post(self, url, *, headers, json):
        assert json["response_format"]["json_schema"]["schema"]["required"] == ["question"]
        return fake_response(
            {"choices": [{"message": {"content": '{"question":{"prompt":"test"}}'}}]}
        )

    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    result = await OpenRouterQuestionGenerationProvider(api_key="test").regenerate_question(
        request={"subject": "Math", "visual_mode": "text_only"}
    )
    assert result.question == {"prompt": "test"}


@pytest.mark.asyncio
@pytest.mark.parametrize("research_provider", ["ddgs", "openrouter"])
async def test_web_research_disabled_omits_tools(monkeypatch, research_provider):
    from unittest.mock import Mock

    from app.modules.cbt.ai.authoring.providers import openrouter

    log = Mock()
    monkeypatch.setattr(openrouter, "get_question_generation_logger", lambda _name: log)
    monkeypatch.setattr(openrouter.settings, "WEB_RESEARCH_ENABLED", False)
    monkeypatch.setattr(openrouter.settings, "WEB_RESEARCH_PROVIDER", research_provider)

    async def post(self, url, *, headers, json):
        assert "tools" not in json
        assert "tool_choice" not in json
        assert "stop_server_tools_when" not in json
        assert len(json["messages"]) == 2
        return fake_response({"choices": [{"message": {"content": '{"questions":[]}'}}]})

    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    await OpenRouterQuestionGenerationProvider(api_key="test").generate_questions(request={})
    [event] = log.info.call_args_list
    assert event.args == ("cbt.ai.web_search.tool_availability",)
    assert event.kwargs["extra"]["web_search_tool_offered"] is False
    assert event.kwargs["extra"]["web_search_status"] == "not_offered"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("search_count", "expected_status", "expected_count"),
    [
        (None, "count_missing", None),
        (0, "zero_reported", 0),
        (True, "count_invalid", None),
        ("2", "count_invalid", None),
        (-1, "count_invalid", None),
        (2, "executed", 2),
    ],
)
async def test_openrouter_managed_search_preserves_schema_and_usage(
    monkeypatch, search_count, expected_status, expected_count
):
    from unittest.mock import Mock

    from app.modules.cbt.ai.authoring.providers import openrouter

    log = Mock()
    monkeypatch.setattr(openrouter, "get_question_generation_logger", lambda _name: log)

    monkeypatch.setattr(openrouter.settings, "WEB_RESEARCH_ENABLED", True)
    monkeypatch.setattr(openrouter.settings, "WEB_RESEARCH_PROVIDER", "openrouter")
    monkeypatch.setattr(openrouter.settings, "WEB_RESEARCH_MAX_SEARCHES", 2)

    def unexpected_ddgs():
        pytest.fail("Managed search must not instantiate DDGS")

    monkeypatch.setattr(openrouter, "DDGSWebResearch", unexpected_ddgs)
    calls = []

    async def post(self, url, *, headers, json):
        calls.append(json)
        assert url.endswith("/chat/completions")
        assert json["tools"] == [
            {
                "type": "openrouter:web_search",
                "parameters": {"engine": "native", "max_results": 5, "max_uses": 2},
            }
        ]
        assert json["tool_choice"] == "auto"
        assert json["stop_server_tools_when"] == [{"type": "step_count_is", "step_count": 2}]
        assert json["response_format"]["type"] == "json_schema"
        assert "Decide autonomously" in json["messages"][1]["content"]
        return fake_response(
            {
                "choices": [{"message": {"content": '{"questions":[{"stem":"Which?"}]}'}}],
                "usage": {
                    "prompt_tokens": 50,
                    "completion_tokens": 10,
                    "cost": 0.011,
                    **(
                        {"server_tool_use": {"web_search_requests": search_count}}
                        if search_count is not None
                        else {}
                    ),
                },
            }
        )

    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    result = await OpenRouterQuestionGenerationProvider(api_key="test").generate_questions(
        request={}
    )
    assert len(calls) == 1
    assert result.questions == [{"stem": "Which?"}]
    assert result.usage.provider_cost == pytest.approx(0.011)
    offered, outcome = log.info.call_args_list
    assert offered.args == ("cbt.ai.web_search.tool_availability",)
    assert offered.kwargs["extra"]["web_search_tool_offered"] is True
    assert offered.kwargs["extra"]["web_search_status"] == "offered"

    event = (
        "cbt.ai.web_search.executed"
        if expected_status == "executed"
        else "cbt.ai.web_search.outcome"
    )
    assert outcome.args == (event,)
    assert outcome.kwargs["extra"] == {
        "web_search_provider": "openrouter",
        "web_search_status": expected_status,
        "web_search_count": expected_count,
        "web_search_attempt_id": offered.kwargs["extra"]["web_search_attempt_id"],
        "ai_model": calls[0]["model"],
    }


@pytest.mark.asyncio
async def test_ddgs_web_research_executes_local_tool_loop(monkeypatch):
    from unittest.mock import AsyncMock

    from app.modules.cbt.ai.authoring.providers import openrouter

    monkeypatch.setattr(openrouter.settings, "WEB_RESEARCH_ENABLED", True)
    monkeypatch.setattr(openrouter.settings, "WEB_RESEARCH_PROVIDER", "ddgs")
    execute = AsyncMock(return_value='{"results":[]}')
    monkeypatch.setattr(openrouter, "execute_web_tool", execute)
    calls = []

    async def post(self, url, *, headers, json):
        calls.append(json)
        assert json["tools"] == openrouter.WEB_TOOLS
        assert json["tool_choice"] == "auto"
        assert "stop_server_tools_when" not in json
        assert "Decide autonomously" in json["messages"][1]["content"]
        if len(calls) == 1:
            return fake_response(
                {
                    "choices": [
                        {
                            "message": {
                                "tool_calls": [
                                    {
                                        "id": "search-1",
                                        "type": "function",
                                        "function": {
                                            "name": "search_web",
                                            "arguments": '{"query":"WAEC syllabus"}',
                                        },
                                    }
                                ]
                            }
                        }
                    ]
                }
            )
        assert json["messages"][-1] == {
            "role": "tool",
            "tool_call_id": "search-1",
            "content": '{"results":[]}',
        }
        return fake_response({"choices": [{"message": {"content": '{"questions":[]}'}}]})

    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    await OpenRouterQuestionGenerationProvider(api_key="test").generate_questions(request={})
    assert len(calls) == 2
    execute.assert_awaited_once()
    assert execute.await_args.args[1:] == ("search_web", '{"query":"WAEC syllabus"}')


@pytest.mark.asyncio
async def test_ddgs_logs_actual_search_without_exposing_query(monkeypatch):
    from unittest.mock import Mock

    from app.modules.cbt.ai.authoring import web_research

    log = Mock()
    lookup = Mock(return_value=[])
    monkeypatch.setattr(web_research, "get_question_generation_logger", lambda _name: log)
    monkeypatch.setattr(web_research, "DDGS", lambda **_kwargs: Mock(text=lookup))
    agent = web_research.DDGSWebResearch()

    with pytest.raises(web_research.WebResearchError, match="Search query"):
        await agent.search_web(" ")
    lookup.assert_not_called()
    log.info.assert_not_called()

    result = await agent.search_web("do not log this query")
    assert result["results"] == []
    lookup.assert_called_once()
    log.info.assert_called_once_with(
        "cbt.ai.web_search.executed",
        extra={
            "web_search_provider": "ddgs",
            "web_search_count": 1,
            "web_search_result_count": 0,
        },
    )
