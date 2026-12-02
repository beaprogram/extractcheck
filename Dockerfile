FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 UV_LINK_MODE=copy
RUN apt-get update && apt-get install -y --no-install-recommends tesseract-ocr && rm -rf /var/lib/apt/lists/* && pip install --no-cache-dir uv==0.13.10
WORKDIR /app
COPY pyproject.toml uv.lock /app/
RUN uv sync --locked --no-dev
COPY . /app/
RUN mkdir -p /data && chown -R 10001:10001 /data
USER 10001:10001
ENV EXTRACTCHECK_DB=/data/reviews.sqlite3
EXPOSE 8000
CMD ["/app/.venv/bin/uvicorn","extractcheck.web:app","--host","0.0.0.0","--port","8000"]
