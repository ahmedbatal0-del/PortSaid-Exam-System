FROM python:3.12-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
RUN apt-get update && apt-get install -y --no-install-recommends fonts-noto-core \
    && rm -rf /var/lib/apt/lists/*
COPY backend/requirements.txt ./backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt
COPY backend/app ./backend/app
COPY backend/scripts ./backend/scripts
COPY database ./database
COPY tools/omr ./tools/omr
EXPOSE 8000
CMD ["sh", "-c", "python -m backend.app.migrations && exec uvicorn backend.app.main:app --host 0.0.0.0 --port 8000"]
