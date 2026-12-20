"""Exercise the API routes with synthetic meals and the real SDK on a fake HTTP transport."""
import base64
import io
import json
from unittest.mock import AsyncMock, Mock

import httpx
import pytest
from openai import AsyncOpenAI
from PIL import Image

from app.api import routes
from app.services import openai_service
from tests.test_story_image import SAMPLE_SUMMARY
from tests.test_weekly_review import SAMPLE_WEEK, WEEK_START

MEAL_TEXT = "焼き鮭一切れ、玄米おにぎり一個、豆腐のみそ汁"
PFC = {"protein": 30, "fat": 15, "carbs": 60, "calories": 495, "comment": "鮭でたんぱく質を補給。"}
CAPTION = "焼き鮭と玄米のお昼。\n\nDay 1\nP 30 / F 15 / C 60 / 495 kcal"
ADVICE = "バナナとヨーグルトで朝のエネルギーを補給。"
WEEK_COMMENT = "木曜はカロリーが高めでした。来週は木曜の夕食を先に決めましょう。"


@pytest.fixture
def fake_openai(monkeypatch):
    """No request leaves the process; collect and inspect the SDK's actual JSON."""
    requests = []
    replies = []

    def respond(request):
        assert request.method == "POST"
        assert request.url.path == "/v1/chat/completions"
        payload = json.loads(request.content)
        requests.append(payload)
        assert payload["model"] == "gpt-6-luna"
        assert payload["reasoning_effort"] == "none"
        assert "max_tokens" not in payload
        assert "temperature" not in payload
        reply, finish = replies.pop(0)
        if isinstance(reply, int):
            return httpx.Response(reply, json={"error": {"message": "synthetic error"}})
        return httpx.Response(
            200,
            json={
                "id": "synthetic",
                "created": 0,
                "model": payload["model"],
                "object": "chat.completion",
                "choices": [
                    {
                        "index": 0,
                        "finish_reason": finish,
                        "message": {"role": "assistant", "content": reply},
                    }
                ],
            },
        )

    monkeypatch.setattr(openai_service.settings, "openai_model", "gpt-6-luna")
    monkeypatch.setattr(
        openai_service,
        "_get_client",
        lambda: AsyncOpenAI(
            api_key="test-only",
            base_url="https://openai.invalid/v1",
            max_retries=0,
            http_client=httpx.AsyncClient(transport=httpx.MockTransport(respond)),
        ),
    )
    return requests, replies


@pytest.fixture(autouse=True)
def no_instagram(monkeypatch):
    publish = AsyncMock(side_effect=AssertionError("Instagram must not be called"))
    monkeypatch.setattr(routes, "publish_story", publish)
    yield
    publish.assert_not_awaited()


@pytest.mark.parametrize("use_image", [False, True])
async def test_analyze_japanese_meal(client, api_headers, fake_openai, use_image):
    requests, replies = fake_openai
    replies.append((json.dumps(PFC, ensure_ascii=False), "stop"))
    if use_image:
        output = io.BytesIO()
        Image.new("RGB", (64, 64), "beige").save(output, "JPEG")
        image = base64.b64encode(output.getvalue()).decode()
        meal = {"image_base64": image}
    else:
        meal = {"description": MEAL_TEXT}
    response = await client.post("/api/v1/meal/analyze", headers=api_headers, json=meal)
    assert response.status_code == 200
    assert response.json()["pfc"] == PFC
    request, = requests
    assert request["max_completion_tokens"] == 500
    assert request["response_format"] == {"type": "json_object"}
    user_content = request["messages"][-1]["content"]
    if use_image:
        assert user_content[0]["image_url"]["url"] == f"data:image/jpeg;base64,{image}"
        assert "食事写真" in user_content[1]["text"]
    else:
        assert MEAL_TEXT in user_content


async def test_generate_caption_without_posting(client, api_headers, fake_openai):
    requests, replies = fake_openai
    replies.extend(
        [(json.dumps(PFC, ensure_ascii=False), "stop"), (f"---\n{CAPTION}\n---", "stop")]
    )
    response = await client.post(
        "/api/v1/meal/post?auto_post=false",
        headers=api_headers,
        json={"total_description": MEAL_TEXT, "date": "2025-06-20T12:00:00"},
    )
    assert response.status_code == 200
    assert response.json()["caption"] == CAPTION
    _, caption_request = requests
    assert "response_format" not in caption_request
    assert caption_request["max_completion_tokens"] == 200
    assert MEAL_TEXT in caption_request["messages"][-1]["content"]


@pytest.mark.parametrize("weekly", [False, True])
@pytest.mark.parametrize("fallback", [False, True])
async def test_story_preview_renders_with_or_without_model_text(
    client, api_headers, fake_openai, monkeypatch, caplog, weekly, fallback,
):
    requests, replies = fake_openai
    if weekly:
        text, option = WEEK_COMMENT, "comment"
        path = f"/api/v1/story/weekly-image?date={WEEK_START}"
        fetch, summary = "fetch_week_summary", SAMPLE_WEEK
        renderer, warning = "create_weekly_image", "weekly_comment_fallback"
    else:
        text, option = ADVICE, "advice"
        path = f"/api/v1/story/image?date={SAMPLE_SUMMARY['date']}"
        fetch, summary = "fetch_daily_summary", SAMPLE_SUMMARY
        renderer, warning = "create_story_image", "daily_advice_fallback"

    spy = Mock(wraps=getattr(routes, renderer))
    monkeypatch.setattr(routes, renderer, spy)
    monkeypatch.setattr(routes, fetch, AsyncMock(return_value=summary))
    replies.append((400 if fallback else text, "stop"))
    response = await client.get(path, headers=api_headers)
    assert response.status_code == 200
    with Image.open(io.BytesIO(response.content)) as image:
        assert image.format == "JPEG"
        assert image.size == (1080, 1920)
    request, = requests
    assert request["max_completion_tokens"] == (200 if weekly else 100)
    assert str(summary.get("start_date") if weekly else "バナナ") in (
        request["messages"][-1]["content"]
    )
    assert spy.call_args.kwargs[option] == (None if fallback else text)
    assert (warning in caplog.text) == fallback


@pytest.mark.parametrize("content, finish", [(None, "stop"), ("途中", "length")])
async def test_empty_or_truncated_response_is_rejected(fake_openai, content, finish):
    _, replies = fake_openai
    replies.append((content, finish))
    with pytest.raises(ValueError, match="完全な回答"):
        await openai_service.generate_story_advice(SAMPLE_SUMMARY, 1)


async def test_incomplete_pfc_json_is_not_treated_as_a_meal(fake_openai):
    _, replies = fake_openai
    replies.append(('{"protein":30}', "stop"))
    with pytest.raises(ValueError, match="calories"):
        await openai_service.analyze_meal_from_text(MEAL_TEXT)


async def test_opt_in_smoke_command_with_fake_transport(fake_openai, capsys, monkeypatch):
    from scripts.luna_smoke import main

    requests, replies = fake_openai
    monkeypatch.setenv("OPENAI_API_KEY", "test-only")
    pfc_json = json.dumps(PFC, ensure_ascii=False)
    outputs = (pfc_json, pfc_json, CAPTION, ADVICE, WEEK_COMMENT)
    replies.extend((result, "stop") for result in outputs)
    await main()
    assert len(requests) == 5
    assert "日次・週次JPEGを検証済み" in capsys.readouterr().out
