# Fitness Trainer Bot — образ для запуска
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

WORKDIR /app

# сначала зависимости (кэш слоёв)
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# затем код
COPY . .

# каталог данных (монтируется томом с хоста)
RUN mkdir -p /app/data/profiles

# Пользователя (UID/GID) задаёт docker-compose.yml через "user:", чтобы он совпадал
# с владельцем ./data на хосте — тогда SQLite может писать в примонтированный том,
# и при этом контейнер НЕ работает от root. См. DEPLOYMENT.md.
CMD ["python", "main.py"]
