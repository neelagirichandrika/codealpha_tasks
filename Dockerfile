# Lean, beginner-friendly production image for FastAPI
FROM python:3.12-slim

# Keep Python output unbuffered (shows logs immediately in Docker / CloudWatch)
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Install dependencies first so Docker caches this layer between code edits
COPY requirements.txt .
RUN pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir -r requirements.txt

# Create a non-root user for better container security
RUN adduser --disabled-password --gecos "" appuser

# Copy application code and static dashboard assets
COPY --chown=appuser:appuser app ./app
COPY --chown=appuser:appuser frontend ./frontend
COPY --chown=appuser:appuser sample_data ./sample_data

USER appuser

EXPOSE 8000

# Lightweight health check used by Docker and orchestrators
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/health', timeout=3)" || exit 1

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
