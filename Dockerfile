# उधारी खाते – AWS (ECS Express Mode / Lightsail containers / कुठेही Docker) साठी
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    FLASK_ENV=production \
    PORT=8080

WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY . .
RUN useradd -m app && chown -R app /app
USER app

EXPOSE 8080
# 1 worker + threads: टेबल तयार करताना दोन workers मध्ये टक्कर होऊ नये म्हणून
CMD ["sh", "-c", "exec gunicorn app:app --workers 1 --threads 4 --timeout 60 --bind 0.0.0.0:${PORT}"]
