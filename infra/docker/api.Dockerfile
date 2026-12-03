# API image, two stages.
#
#   runtime  - production image (WP0B). Runtime dependencies only: no dev
#              extras, no tests/eval/scenarios/client packages. Non-root.
#   dev      - default target, keeps the local compose workflow working
#              (`docker compose run --rm api pytest -q` needs pytest and
#              tests/). The production compose file pins `target: runtime`.
#
FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

RUN useradd --create-home --uid 10001 --shell /usr/sbin/nologin app

# Runtime dependencies and the application package.
COPY apps/api/pyproject.toml ./pyproject.toml
COPY apps/api/app ./app
RUN pip install --upgrade pip && pip install .

# Alembic assets: the one-shot migrate service runs `alembic upgrade head`.
COPY apps/api/migrations ./migrations
COPY apps/api/alembic.ini ./alembic.ini

# Runtime service entrypoints: detection scheduler and smoke runner. No other
# scripts ship in the production image.
COPY scripts/run_scheduler.py scripts/run_smoke.py scripts/__init__.py ./scripts/

# The smoke monitoring registry: the list of deployed services and their
# probes. The runner reads it at start-up.
COPY config ./config

# Docker seeds a fresh named volume from this mountpoint, including ownership.
RUN install -d -o app -g app /var/lib/investigator-smoke && chown -R app:app /app

USER app

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]


FROM runtime AS dev

# Local development image: dev extras + the test/eval assets the local
# compose workflow executes inside the container. Root again here, because
# installing into the system site-packages needs it; the production image
# (target: runtime) stays non-root.
USER root

RUN pip install ".[dev]"
COPY apps/api/tests ./tests
COPY eval ./eval
COPY scenarios ./scenarios
COPY packages ./packages
COPY scripts ./scripts
RUN chown -R app:app /app
USER app
