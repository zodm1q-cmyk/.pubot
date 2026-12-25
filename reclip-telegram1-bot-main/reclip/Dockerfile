FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DOWNLOADS_PATH=/downloads \
    HOST=0.0.0.0

RUN apt-get update && \
    apt-get install -y --no-install-recommends ffmpeg ca-certificates curl unzip && \
    curl -fsSL https://deno.land/install.sh | DENO_INSTALL=/usr/local sh && \
    deno --version && \
    rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .

EXPOSE 8899
CMD ["gunicorn", "--bind", "0.0.0.0:8899", "--workers", "1", "--threads", "8", "--timeout", "1200", "--graceful-timeout", "30", "--access-logfile", "-", "--error-logfile", "-", "app:app"]
