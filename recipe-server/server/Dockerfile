FROM python:3.12-slim-bookworm

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
RUN playwright install --with-deps chromium

# Background removal for panel photos (cutout.py): rembg's IS-Net general model, 170 MB
ADD https://github.com/danielgatis/rembg/releases/download/v0.0.0/isnet-general-use.onnx /models/isnet-general-use.onnx

COPY . .

EXPOSE 8000
# YouTube and TikTok break yt-dlp faster than stable releases ship, so refresh to the nightly (--pre) in the background,
# retrying until the network is up (it isn't yet at boot); the pinned one runs meanwhile.
# shortcut: unreviewed nightly code runs in the process holding the Firebase admin key, and a bad nightly
# breaks video imports on a restart; pin a version (or run yt-dlp in its own container) if that ever bites.
CMD ["sh", "-c", "(for i in 1 2 3 4 5 6 7 8 9 10; do pip install -q --no-cache-dir -U --pre 'yt-dlp[default,curl-cffi]' && break; sleep 30; done) & exec uvicorn app:app --host 0.0.0.0 --port 8000"]
