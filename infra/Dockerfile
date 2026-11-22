# Application image: CLI, scheduler and agent workers (not rendering, not publishing credentials).
FROM python:3.12-slim-bookworm AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 COMIC_SPY_HOME=/app
RUN apt-get update && apt-get install -y --no-install-recommends postgresql-client \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 10001 comicspy
WORKDIR /app
COPY pyproject.toml README.md requirements.lock ./
COPY app ./app
RUN pip install -r requirements.lock && pip install --no-deps . && pip check
COPY db ./db
COPY data ./data
COPY FORMAT_PLAYBOOK.md ./
COPY docs/plan ./docs/plan
COPY assets ./assets
COPY tests/fixtures ./tests/fixtures
USER comicspy
ENTRYPOINT ["comic-spy"]
CMD ["health"]
