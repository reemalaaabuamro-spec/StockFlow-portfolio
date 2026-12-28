FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY alembic.ini ./
COPY app app
COPY migrations migrations
COPY scripts scripts
COPY tests tests

# Not root. The two folders are owned by the app, and new volumes copy that ownership.
RUN useradd --uid 10001 --no-create-home stockflow \
    && mkdir -p /secrets /data/imports \
    && chown stockflow /secrets /data/imports
USER stockflow

# Puts the generated secrets in the environment, then runs the command (see app/container.py).
ENTRYPOINT ["python", "-m", "app.container"]
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
