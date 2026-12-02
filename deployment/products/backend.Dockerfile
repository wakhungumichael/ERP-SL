FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends libpq-dev libcairo2 libpango-1.0-0 libpangoft2-1.0-0 libffi-dev shared-mime-info tesseract-ocr poppler-utils && rm -rf /var/lib/apt/lists/*
COPY backend/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt && pip install --no-cache-dir gunicorn redis whitenoise
COPY backend /app/backend
EXPOSE 8080
