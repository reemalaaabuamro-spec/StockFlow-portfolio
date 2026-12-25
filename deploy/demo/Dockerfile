# The demo in one image (scripts/demo_server.py, docs/deploy.md). Build from the root of the repository:
#   docker build --file deploy/demo/Dockerfile --tag stockflow-demo .
FROM node:24-slim AS page
WORKDIR /page
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend .
RUN VITE_API_URL=/api VITE_DEMO_ACCOUNTS=true VITE_LIVE_DEMO=true npm run build

FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends postgresql postgresql-client \
    && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY alembic.ini ./
COPY app app
COPY migrations migrations
COPY scripts scripts
COPY --from=page /page/dist page
RUN python -m compileall -q app scripts migrations \
    && useradd --uid 10001 --no-create-home stockflow && mkdir /demo && chown stockflow /demo
USER stockflow
# Slow work happens here once, not on every start.
RUN python -m scripts.demo_server prepare
CMD ["python", "-m", "scripts.demo_server"]
