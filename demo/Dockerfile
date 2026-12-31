FROM python:3.12-slim-bookworm@sha256:632b142d1919e68b62ff253ce73cec78dc0ea7ae7809f096f50e36311ac3d0b2 AS base
WORKDIR /app
COPY requirements-build.lock .
RUN --mount=type=cache,target=/root/.cache/pip \
    python -m pip install --only-binary=:all: --upgrade "$(grep '^pip==' requirements-build.lock)"

FROM base AS builder
RUN --mount=type=cache,target=/root/.cache/pip \
    python -m pip install --only-binary=:all: -r requirements-build.lock && python -m pip check
ARG RUNTIME_LOCK=requirements.lock
COPY ${RUNTIME_LOCK} requirements.lock
RUN --mount=type=cache,target=/root/.cache/pip \
    python -m pip install --no-build-isolation --prefix=/install -r requirements.lock

FROM base AS runtime
ENV PYTHONPATH=/app/src:/app PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    SPARK_LOCAL_IP=127.0.0.1 PYSPARK_PYTHON=python CHESS_CONTAINER=1
RUN apt-get update && apt-get upgrade -y && apt-get install -y --no-install-recommends openjdk-17-jre-headless \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd -g 10001 chess && useradd -m -u 10001 -g chess chess
COPY --from=builder /install/ /usr/local/
COPY --from=builder /app/requirements.lock .
COPY LICENSE THIRD_PARTY_NOTICES.md ./
RUN python -m pip check && python -c "import chess, psycopg, pyarrow, pyspark, zstandard"
COPY src/chess_lakehouse/__init__.py src/chess_lakehouse/models.py src/chess_lakehouse/framing.py src/chess_lakehouse/checksums.py src/chess_lakehouse/
COPY src/chess_lakehouse/optimized/*.py src/chess_lakehouse/optimized/
COPY src/chess_lakehouse/migrations/*.sql src/chess_lakehouse/migrations/
COPY config/pipeline.toml config/
COPY sql/analytics/*.sql sql/analytics/
COPY tests/fixtures/games.pgn tests/fixtures/
COPY demo/*.py demo/
USER 10001:10001
ENTRYPOINT ["python", "-m", "demo.run"]

FROM runtime AS tests
USER root
COPY requirements-test.lock .
RUN --mount=type=cache,target=/root/.cache/pip \
    python -m pip install --only-binary=:all: -r requirements-test.lock && python -m pip check \
    && python -m pip uninstall -y pip && rm -rf /usr/local/lib/python3.12/ensurepip
USER 10001:10001
COPY src/chess_lakehouse/pipeline.py src/chess_lakehouse/schema.sql src/chess_lakehouse/
COPY tests/test_*.py tests/

FROM runtime AS demo
USER root
# The final containers run preinstalled code and have no package installer.
RUN python -m pip uninstall -y pip && rm -rf /usr/local/lib/python3.12/ensurepip
USER 10001:10001
