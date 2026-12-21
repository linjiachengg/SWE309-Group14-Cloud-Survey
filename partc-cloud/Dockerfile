FROM node:24-bookworm-slim AS frontend
WORKDIR /build
COPY web/package*.json ./
RUN npm ci --no-audit --no-fund
COPY web/ ./
RUN npm run build

FROM python:3.12-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /srv
COPY requirements-cloud.lock ./
RUN pip install --no-cache-dir -r requirements-cloud.lock && pip check
COPY --from=frontend /build/dist/ ./web/dist/
COPY app/*.py ./app/
COPY jobs/*.py ./jobs/
RUN chmod -R a+rX /srv
USER 65532:65532
CMD ["sh","-c","exec python -m uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8080} --no-access-log"]
