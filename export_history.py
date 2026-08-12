"""Экспорт истории тренировок из data/bot.db в JSON и текст.

Запуск:
    python export_history.py                       # все пользователи
    python export_history.py --user 123456789      # только один telegram id
    python export_history.py --db /path/to/bot.db  # другой путь к базе

Создаёт рядом:
    workout_history.json  — полная структура (для программ/нейронки)
    workout_history.txt   — компактный человекочитаемый текст (удобно вставить в чат с ИИ)
"""
import argparse
import json
import os
import sqlite3
from collections import defaultdict

WEEKDAYS = ["Понедельник", "Вторник", "Среда", "Четверг", "Пятница", "Суббота", "Воскресенье"]
CATEGORIES = {"chest": "Грудь", "back": "Спина", "arms": "Руки",
              "legs": "Ноги", "shoulders": "Плечи"}


def _fmt_date(iso: str):
    # даты хранятся как ISO ('2026-07-07 19:50:00.123+00:00'); берём дату/время без микросекунд
    if not iso:
        return "", None
    s = iso.replace("T", " ")
    date = s[:16]  # YYYY-MM-DD HH:MM
    wd = None
    try:
        from datetime import datetime
        wd = WEEKDAYS[datetime.fromisoformat(iso).weekday()]
    except Exception:
        pass
    return date, wd


def export(db_path: str, only_user: int | None):
    if not os.path.exists(db_path):
        raise SystemExit(f"База не найдена: {db_path}")
    con = sqlite3.connect(db_path)
    con.row_factory = sqlite3.Row

    q = "SELECT * FROM sessions WHERE status='finished'"
    params = ()
    if only_user is not None:
        q += " AND user_id=?"
        params = (only_user,)
    q += " ORDER BY started_at"
    sessions = con.execute(q, params).fetchall()

    data = []
    for ws in sessions:
        sets = con.execute(
            "SELECT exercise_name, weight, reps, set_index, created_at "
            "FROM sets WHERE session_id=? ORDER BY created_at, id", (ws["id"],)).fetchall()
        by_ex = defaultdict(list)
        for st in sets:
            by_ex[st["exercise_name"]].append({"weight": st["weight"], "reps": st["reps"]})
        date, wd = _fmt_date(ws["started_at"])
        data.append({
            "session_id": ws["id"],
            "user_id": ws["user_id"],
            "category": CATEGORIES.get(ws["category"], ws["category"]),
            "date": date,
            "weekday": wd,
            "comment": ws["comment"],
            "exercises": [{"name": n, "sets": v} for n, v in by_ex.items()],
        })
    con.close()

    out_dir = os.path.dirname(db_path) or "."
    json_path = os.path.join(out_dir, "workout_history.json")
    txt_path = os.path.join(out_dir, "workout_history.txt")

    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

    lines = []
    for w in data:
        head = f"{w['date']} {w['weekday'] or ''} — {w['category']}".strip()
        lines.append(head)
        for ex in w["exercises"]:
            sets_s = ", ".join(
                f"{('%g' % s['weight']) if s['weight'] is not None else '?'}×{s['reps'] if s['reps'] is not None else '?'}"
                for s in ex["sets"])
            lines.append(f"  {ex['name']}: {sets_s}")
        if w["comment"]:
            lines.append(f"  💬 {w['comment']}")
        lines.append("")
    with open(txt_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))

    print(f"Готово: {len(data)} тренировок.")
    print(f"→ {json_path} (полная структура)")
    print(f"→ {txt_path}  (текст для нейронки)")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=os.getenv("DB_PATH", "data/bot.db"))
    ap.add_argument("--user", type=int, default=None)
    args = ap.parse_args()
    export(args.db, args.user)
