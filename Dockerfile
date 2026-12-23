# ---- 1. build the React frontend ----
FROM node:22-alpine AS web
WORKDIR /web
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# ---- 2. runtime: FastAPI + k6 ----
FROM grafana/k6:latest AS k6

FROM python:3.12-slim
COPY --from=k6 /usr/bin/k6 /usr/local/bin/k6
WORKDIR /app
ENV PYTHONUNBUFFERED=1 K6_BINARY=k6 DATABASE_URL=sqlite:////data/loadforge.db \
    SCRIPTS_DIR=/data/generated_scripts REPORTS_DIR=/data/reports FRONTEND_DIST=/app/frontend/dist
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY backend/app ./backend/app
COPY --from=web /web/dist ./frontend/dist
RUN useradd -m loadforge && mkdir -p /data && chown loadforge /data
USER loadforge
WORKDIR /app/backend
EXPOSE 8000
HEALTHCHECK CMD python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8000/api/health')"
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
