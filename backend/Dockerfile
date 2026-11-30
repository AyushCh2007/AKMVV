FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY alembic.ini .
COPY alembic ./alembic
COPY tests ./tests
USER 10001:10001

CMD ["sh", "-c", "alembic upgrade head && python -m app.core.seed && exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --forwarded-allow-ips='*'"]
