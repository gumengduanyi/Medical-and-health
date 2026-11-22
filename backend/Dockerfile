FROM mcr.microsoft.com/playwright/python:v1.55.0-noble

WORKDIR /app

COPY requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

COPY requirements-leaflet-pdf.txt ./requirements-leaflet-pdf.txt
RUN pip install --no-cache-dir --no-deps -r requirements-leaflet-pdf.txt

COPY requirements-migrations.txt ./requirements-migrations.txt
RUN pip install --no-cache-dir -r requirements-migrations.txt

COPY . .

ENV PYTHONUNBUFFERED=1
ENV PYTHONDONTWRITEBYTECODE=1

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]