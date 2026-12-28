# syntax=docker/dockerfile:1
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    APP_HOST=0.0.0.0 \
    APP_PORT=8000 \
    APP_ENV=production \
    CORS_ALLOWED_ORIGINS="[]" \
    DUCKDB_EXTENSION_DIRECTORY=/opt/duckdb-extensions \
    DATA_CACHE_DIR=/var/lib/telcocrib

WORKDIR /opt/telcocrib
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
    && groupadd --gid 10001 telcocrib \
    && useradd --no-create-home --uid 10001 --gid 10001 telcocrib \
    && install -d -m 0700 -o 10001 -g 10001 /var/lib/telcocrib
RUN python - <<'PY'
from gzip import GzipFile
from os import environ
from pathlib import Path
from shutil import copyfileobj
from urllib.request import urlopen

import duckdb

root = Path(environ["DUCKDB_EXTENSION_DIRECTORY"])
with duckdb.connect(config={"extension_directory": str(root)}) as db:
    version = db.execute("PRAGMA version").fetchone()[0]
    platform = db.execute("PRAGMA platform").fetchone()[0]
    target = root / version / platform
    target.mkdir(parents=True)
    for name in ("httpfs", "aws"):
        filename = f"{name}.duckdb_extension"
        with urlopen("https://extensions.duckdb.org/" + version + "/" + platform + "/" + filename + ".gz", timeout=60) as response:
            with GzipFile(fileobj=response) as source, (target / filename).open("wb") as destination:
                copyfileobj(source, destination)
        db.execute(f"LOAD {name}")
PY
COPY app/ app/
USER 10001:10001
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s CMD ["python", "-c", "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:' + os.environ['APP_PORT'] + '/api/v1/health', timeout=3).close()"]
CMD ["python", "-m", "app.main"]
