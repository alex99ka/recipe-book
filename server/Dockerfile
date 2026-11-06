FROM python:3.12-slim-bookworm

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
RUN playwright install --with-deps chromium

COPY . .

EXPOSE 8000
# YouTube and TikTok break old yt-dlp within weeks, so refresh it on every start;
# offline, the pinned one from requirements.txt still runs.
CMD ["sh", "-c", "pip install -q --no-cache-dir -U 'yt-dlp[default]' || true; exec uvicorn app:app --host 0.0.0.0 --port 8000"]
