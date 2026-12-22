FROM python:3.12.10-slim-bookworm AS backend

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

RUN python -c "import sys; assert sys.version_info[:3] == (3, 12, 10)"

RUN groupadd --gid 1000 app \
    && useradd --uid 1000 --gid app --create-home app

COPY --chown=app:app pyproject.toml ./
COPY --chown=app:app backend/ ./backend/
RUN python -m pip install .

RUN mkdir -p /app/backend/staticfiles /app/media \
    && chown -R app:app /app

WORKDIR /app/backend
USER app
EXPOSE 8000

# The application command is defined in orchestration/compose.yaml.
