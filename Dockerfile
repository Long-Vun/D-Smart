FROM python:3.10-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DSMART_CLOUD_MODE=1 \
    DSMART_NO_PRELOAD=1

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    libglib2.0-0 \
    libgl1 \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 10001 --shell /bin/false dsmart

COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

COPY 1_MO_WEB /app/1_MO_WEB
COPY 2_MODELS /app/2_MODELS
COPY 3_CODE_THUAT_TOAN /app/3_CODE_THUAT_TOAN
COPY 4_TRAIN_VA_XUAT_MODEL /app/4_TRAIN_VA_XUAT_MODEL
COPY 6_KIEM_THU_TESTS /app/6_KIEM_THU_TESTS

RUN chown -R dsmart:dsmart /app/1_MO_WEB

USER dsmart

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD python -c "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:' + os.environ.get('PORT', '8000') + '/healthz', timeout=3)"

CMD ["sh", "-c", "python 1_MO_WEB/d_smart_park_web_server.py --host 0.0.0.0 --port ${PORT:-8000} --no-tunnel"]
