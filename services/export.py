"""Формирование файлов истории тренировок прямо из бота (JSON + TXT)."""
from __future__ import annotations

import io
import json

from sqlalchemy.ext.asyncio import AsyncSession

import db
from services.workout import WEEKDAYS, fmt_sets


async def build_history(s: AsyncSession, uid: int) -> tuple[list[dict], str, str]:
    """-> (данные, json_text, txt_text)"""
    sessions = await db.all_finished_sessions(s, uid)
    titles = await db.categories_map(s, uid)
    data: list[dict] = []
    for ws in sessions:
        groups = await db.session_exercise_groups(s, ws.id)
        comments = await db.list_session_comments(s, ws.id)
        data.append({
            "date": ws.started_at.strftime("%Y-%m-%d %H:%M"),
            "weekday": WEEKDAYS[ws.started_at.weekday()],
            "category": titles.get(ws.category, ws.category),
            "exercises": [
                {"name": g["name"],
                 "sets": [dict(weight=x[0], reps=x[1],
                               **({"note": x[2]} if len(x) > 2 and x[2] else {}))
                          for x in g["pairs"]]}
                for g in groups
            ],
            "comments": [{"time": c.created_at.strftime("%Y-%m-%d %H:%M"), "text": c.text}
                         for c in comments],
        })

    json_text = json.dumps(data, ensure_ascii=False, indent=2)

    lines: list[str] = []
    for w in data:
        lines.append(f"{w['date']} {w['weekday']} — {w['category']}")
        for ex in w["exercises"]:
            pairs = [(x["weight"], x["reps"], x.get("note")) for x in ex["sets"]]
            lines.append(f"  {ex['name']}: {fmt_sets(pairs)}")
        for c in w["comments"]:
            lines.append(f"  💬 [{c['time']}] {c['text']}")
        lines.append("")
    txt_text = "\n".join(lines) if lines else "Пока нет завершённых тренировок."
    return data, json_text, txt_text


def as_file(text: str, name: str):
    from aiogram.types import BufferedInputFile
    return BufferedInputFile(io.BytesIO(text.encode("utf-8")).getvalue(), filename=name)
