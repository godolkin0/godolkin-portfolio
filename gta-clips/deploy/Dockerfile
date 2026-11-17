# The clip worker. Code lives in /app; everything that is yours (config, .env,
# inbox, renders, state) lives in /data, a folder mounted from the host.
FROM python:3.12.12-slim-bookworm

RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY clipper ./clipper
COPY assets ./assets

ENV CLIPPER_ROOT=/data \
    CLIPPER_HOST=0.0.0.0 \
    HF_HOME=/data/state/models \
    PYTHONUNBUFFERED=1

EXPOSE 8787
# The worker refuses to start on 0.0.0.0 without CLIPPER_TOKEN in .env.
CMD ["python", "-m", "clipper", "serve"]
