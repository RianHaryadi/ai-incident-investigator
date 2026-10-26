FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Install runtime + dev dependencies from pyproject (extras `dev` included so
# pytest can run inside the container).
COPY apps/api/pyproject.toml ./pyproject.toml
COPY apps/api/app ./app
RUN pip install --upgrade pip && pip install ".[dev]"

COPY apps/api/tests ./tests
COPY apps/api/migrations ./migrations
COPY apps/api/alembic.ini ./alembic.ini
COPY scripts ./scripts
COPY scenarios ./scenarios
COPY eval ./eval

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
