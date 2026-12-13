# Optional container build. Native Debian install (deploy/install-debian.sh) is the primary path.
FROM node:22-bookworm-slim AS ui
WORKDIR /src/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    SM_DATA_DIR=/data SM_BIND=0.0.0.0 SM_PORT=8600 SM_STATIC_DIR=/app/frontend/dist
RUN useradd --system --uid 10001 --home /data stockmonitor && mkdir -p /data && chown stockmonitor /data
WORKDIR /app/backend
COPY backend/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY backend/stockmonitor ./stockmonitor
COPY scripts /app/scripts
COPY --from=ui /src/frontend/dist /app/frontend/dist
USER stockmonitor
VOLUME /data
EXPOSE 8600
HEALTHCHECK --interval=60s --timeout=5s CMD python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8600/api/health',timeout=3)"
CMD ["python", "-m", "stockmonitor"]
