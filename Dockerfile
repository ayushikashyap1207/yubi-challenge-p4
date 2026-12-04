# Deliberately small runtime: pydantic + PyYAML only. SQLite is in the stdlib.
# Linux wheels are vendored for both arm64 and x86_64 so the build does not
# depend on PyPI availability or speed. The base index is pinned by digest.
FROM python:3.11-slim@sha256:7032841967d07aa3353905945dc186901c89b6b319c61425f4439f677a4a8a34

ARG INSTALL_DEV=0

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONHASHSEED=0 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

COPY vendor ./vendor
COPY requirements.txt requirements-dev.txt ./
RUN if [ "$INSTALL_DEV" = "1" ]; then \
        pip install --no-index --find-links=/app/vendor -r requirements-dev.txt; \
    else \
        pip install --no-index --find-links=/app/vendor -r requirements.txt; \
    fi

COPY policies ./policies
COPY src ./src
COPY tests ./tests
COPY pyproject.toml README.md SUBMISSION.md ./
RUN mkdir -p artifacts data/sample \
    && useradd --create-home --uid 10001 appuser \
    && chown -R appuser:appuser /app

USER appuser

# The default command is the one-command end-to-end demo. It needs no network,
# API key, database service, or browser.
CMD ["python", "-m", "src.cli", "demo", "--calls", "1000", "--out", "artifacts"]
