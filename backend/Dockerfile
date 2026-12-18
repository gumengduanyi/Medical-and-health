FROM mcr.microsoft.com/playwright/python:v1.55.0-noble AS core

WORKDIR /app

ENV PYTHONUNBUFFERED=1
ENV PYTHONDONTWRITEBYTECODE=1

COPY requirements*.txt ./
RUN pip install --no-cache-dir -r requirements-core.txt -r requirements-migrations.txt

FROM core AS notification-worker
COPY . .
CMD ["python", "-m", "app.notification_worker"]

FROM core AS ocr-worker
RUN pip install --no-cache-dir -r requirements-ocr.txt
COPY . .
CMD ["python", "-m", "app.ocr_queue_worker"]

FROM core AS api
RUN pip install --no-cache-dir -r requirements.txt -r requirements-leaflet-pdf.txt
COPY . .
EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]

FROM api AS api-reranker
RUN pip install --no-cache-dir -r requirements-reranker.txt

FROM api AS backend