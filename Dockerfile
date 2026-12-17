FROM python:3.12-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 DATA=/data REDIS_URL=redis://redis:6379
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY *.py *.sql *.html ./
COPY scripts scripts
COPY tests tests
