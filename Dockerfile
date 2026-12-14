FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    MONOBOT_HOST=0.0.0.0 \
    MONOBOT_PORT=8787 \
    MONOBOT_DATA=/data

RUN apt-get update && apt-get install -y --no-install-recommends \
    openssh-client \
    curl \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY monobot ./monobot
COPY public ./public
COPY docs ./docs

VOLUME ["/data"]
EXPOSE 8787

HEALTHCHECK --interval=30s --timeout=5s --start-period=5s --retries=3 \
  CMD curl -fsS http://127.0.0.1:${MONOBOT_PORT}/api/health || exit 1

CMD ["python", "-m", "monobot", "start", "--no-browser"]
