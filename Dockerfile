FROM python:3.11-alpine

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HOST=0.0.0.0 \
    PORT=5000

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY zinsearch_ui/ ./zinsearch_ui/

RUN mkdir -p data \
    && adduser -D appuser \
    && chown -R appuser:appuser /app

USER appuser

EXPOSE 5000

CMD ["gunicorn", "--workers=1", "--threads=2", "--bind=0.0.0.0:5000", "zinsearch_ui.app:create_app()"]
