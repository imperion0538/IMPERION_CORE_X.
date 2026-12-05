FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY quantum ./quantum
CMD ["sh", "-c", "uvicorn quantum.app:app --host 0.0.0.0 --port ${PORT:-8080}"]
