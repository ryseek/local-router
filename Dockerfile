FROM node:22-alpine AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
RUN npm run build

FROM python:3.12-slim AS rt
RUN pip install --no-cache-dir uv
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev
COPY src/ ./src/
COPY alembic/ ./alembic/
COPY alembic.ini entrypoint.sh ./
RUN chmod +x entrypoint.sh
COPY --from=web /web/dist ./web/dist
ENV PATH="/app/.venv/bin:${PATH}" \
    STATIC_DIR=/app/web/dist \
    PYTHONUNBUFFERED=1
EXPOSE 8000
ENTRYPOINT ["/app/entrypoint.sh"]
