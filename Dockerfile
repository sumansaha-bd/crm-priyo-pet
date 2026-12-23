FROM node:22-slim AS web
WORKDIR /web
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.13-slim-trixie
# trixie ships postgresql-client 17, matching postgres:17 in docker-compose.yml.
# pango/harfbuzz: Bangla text shaping in PDFs. postgresql-client: backups.
RUN apt-get update && apt-get install -y --no-install-recommends libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz-subset0 postgresql-client \
 && rm -rf /var/lib/apt/lists/* && useradd -m app
WORKDIR /srv/backend
COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY backend/ ./
COPY --from=web /web/dist /srv/frontend/dist
RUN mkdir -p /data/files /data/backups && chown -R app /data
USER app
ENV STORAGE_DIR=/data/files BACKUP_DIR=/data/backups PYTHONUNBUFFERED=1
CMD ["sh", "-c", "python -m app.migrate && exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 2 --proxy-headers --forwarded-allow-ips='*'"]
