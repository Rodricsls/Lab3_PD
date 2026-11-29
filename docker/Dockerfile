# API de toma de pedidos. Datos y credenciales no van en la imagen (volumen y .env).
FROM python:3.12.12-slim-bookworm

WORKDIR /app
COPY docker/requirements-api.txt .
RUN pip install --no-cache-dir -r requirements-api.txt

COPY src/ src/
ENV PYTHONPATH=/app/src \
    PYTHONUNBUFFERED=1 \
    DATOS_DIR=/datos \
    MLFLOW_DISABLE_AGENT_HINT=1

RUN useradd --create-home --uid 10001 app
USER app
EXPOSE 8000

HEALTHCHECK --interval=15s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import urllib.request as u; u.urlopen('http://localhost:8000/health', timeout=4)" || exit 1

CMD ["uvicorn", "novadist.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
