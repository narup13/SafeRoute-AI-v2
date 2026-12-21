FROM python:3.12-slim

WORKDIR /app

COPY backend/requirements.txt ./backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt

COPY backend ./backend
COPY data ./data

ENV DATA_MODE=demo
ENV SNAPSHOT_PATH=/app/data/fixtures/demo_graph_snapshot.json
ENV SQLITE_PATH=/app/data/runtime/saferoute.sqlite
ENV PORT=8000

EXPOSE 8000

CMD ["sh", "-c", "cd backend && uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
