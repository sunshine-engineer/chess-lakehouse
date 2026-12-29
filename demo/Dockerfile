FROM python:3.12-slim-bookworm@sha256:e697c81897302a4c4333bade000d98038fbb21eb064f8ee1fd42d02ebcd9d337
ENV PYTHONPATH=/app/src PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    SPARK_LOCAL_IP=127.0.0.1 PYSPARK_PYTHON=python CHESS_CONTAINER=1
RUN apt-get update && apt-get install -y --no-install-recommends openjdk-17-jre-headless \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd -g 10001 chess && useradd -m -u 10001 -g chess chess
WORKDIR /app
COPY requirements.lock .
RUN --mount=type=cache,target=/root/.cache/pip pip install -r requirements.lock
COPY src/chess_lakehouse/__init__.py src/chess_lakehouse/models.py src/chess_lakehouse/framing.py src/chess_lakehouse/pipeline.py src/chess_lakehouse/schema.sql src/chess_lakehouse/
COPY src/chess_lakehouse/optimized/ src/chess_lakehouse/optimized/
COPY src/chess_lakehouse/migrations/00[12]*.sql src/chess_lakehouse/migrations/
COPY config/pipeline.toml config/
COPY tests/test_v2*.py tests/test_framing.py tests/test_pipeline.py tests/
COPY tests/fixtures/games.pgn tests/fixtures/
COPY demo/run.py demo/
USER 10001:10001
ENTRYPOINT ["python", "demo/run.py"]
