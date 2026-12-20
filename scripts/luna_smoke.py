"""Opt-in OpenAI-only smoke test. Uses five requests with synthetic data; never publishes."""
import asyncio
import base64
import io
import os
from datetime import date, timedelta

from PIL import Image, ImageDraw

from app.config import settings
from app.services import openai_service
from app.services.story_image import create_story_image
from app.services.weekly_image import create_weekly_image
from app.services.weekly_review import score_week


def _meal_image() -> str:
    image = Image.new("RGB", (256, 256), "#806040")
    draw = ImageDraw.Draw(image)
    draw.ellipse((16, 16, 240, 240), fill="white")
    draw.ellipse((58, 80, 135, 155), fill="ivory", outline="lightgray")
    draw.rounded_rectangle((122, 100, 197, 160), radius=14, fill="salmon")
    draw.ellipse((103, 162, 175, 192), fill="forestgreen")
    with io.BytesIO() as output:
        image.save(output, format="JPEG")
        return base64.b64encode(output.getvalue()).decode()


def _check_render(data: bytes) -> None:
    with Image.open(io.BytesIO(data)) as image:
        if image.format != "JPEG" or image.size != (1080, 1920):
            raise RuntimeError("プレビューの形式またはサイズが不正です")
        image.load()


async def main() -> None:
    if not os.environ.get("OPENAI_API_KEY"):
        raise SystemExit("検証用 OPENAI_API_KEY を環境変数に設定してください（.env のみは不可）。")
    if settings.openai_model != "gpt-6-luna":
        raise SystemExit("OPENAI_MODEL=gpt-6-luna を指定してください。")
    service = openai_service
    description = "焼き鮭一切れ、玄米おにぎり一個、ほうれん草のおひたし"
    pfc = await service.analyze_meal_from_text(description)
    photo_pfc = await service.analyze_meal_from_image(
        _meal_image(), "焼き鮭、玄米、ほうれん草を模したイラストです。"
    )
    caption = await service.generate_caption(pfc, description, day_number=1)
    summary = {
        "date": "2026-09-07",
        "total_calories": 1600,
        "calorie_goal": 1800,
        "nutrients": {"protein_g": 90, "fat_g": 45, "carbs_g": 200},
        "meals": [
            {"time": "08:00", "description": "ヨーグルトとバナナ", "calories": 350},
            {"time": "12:30", "description": description, "calories": 550},
            {"time": "19:00", "description": "鶏肉と野菜の定食", "calories": 700},
        ],
    }
    start = date.fromisoformat(summary["date"])
    week = {
        "start_date": start.isoformat(),
        "end_date": (start + timedelta(days=6)).isoformat(),
        "week_total_calories": summary["total_calories"],
        "daily": [
            summary,
            *[
                {"date": (start + timedelta(days=i)).isoformat(), "meals": []}
                for i in range(1, 7)
            ],
        ],
    }
    score = score_week(week)
    advice = await service.generate_story_advice(summary, 1)
    comment = await service.generate_weekly_review(week, score)
    if not all(value.strip() for value in (caption, advice, comment)):
        raise RuntimeError("投稿文またはコメントが空です")
    if pfc.calories <= 0 or photo_pfc.calories <= 0:
        raise RuntimeError("サンプル食事の推定カロリーが正の値ではありません")
    _check_render(create_story_image(summary, day_number=1, advice=advice))
    _check_render(create_weekly_image(week, score, comment=comment))
    print(f"PFC（テキスト）: {pfc.model_dump_json()}")
    print(f"PFC（画像）: {photo_pfc.model_dump_json()}")
    print(f"投稿文:\n{caption}\n日次: {advice}\n週次: {comment}")
    print("日次・週次JPEGを検証済み。Instagram投稿なし。")


if __name__ == "__main__":
    asyncio.run(main())
