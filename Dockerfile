FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    OMP_NUM_THREADS=2 \
    OPENBLAS_NUM_THREADS=2 \
    MKL_NUM_THREADS=2 \
    NUMEXPR_NUM_THREADS=2 \
    DSMART_CLOUD_MODE=1 \
    DSMART_NO_PRELOAD=0 \
    DSMART_INFER_BACKEND=onnx \
    DSMART_DB_PATH=/app/data/dsmart_park_web.db

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    libglib2.0-0 \
    libgl1 \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 10001 --shell /bin/false dsmart

COPY requirements.txt requirements-web.txt /app/
ARG INSTALL_TORCH=0
RUN pip install --no-cache-dir -r requirements-web.txt && \
    if [ "$INSTALL_TORCH" = "1" ]; then \
      pip install --no-cache-dir --index-url https://download.pytorch.org/whl/cpu torch torchvision && \
      pip install --no-cache-dir -r requirements.txt; \
    fi

COPY 1_MO_WEB /app/1_MO_WEB
COPY 2_MODELS /app/2_MODELS
COPY 3_CODE_THUAT_TOAN /app/3_CODE_THUAT_TOAN
COPY 4_TRAIN_VA_XUAT_MODEL /app/4_TRAIN_VA_XUAT_MODEL
COPY 5_DATASETS/fpv_dataset_builder.py /app/5_DATASETS/fpv_dataset_builder.py
COPY 6_KIEM_THU_TESTS /app/6_KIEM_THU_TESTS

RUN mkdir -p /app/data && chown -R dsmart:dsmart /app/1_MO_WEB /app/data

USER dsmart

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD python -c "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:' + os.environ.get('PORT', '8000') + '/readyz', timeout=3)"

CMD ["sh", "-c", "exec python 1_MO_WEB/d_smart_park_web_server.py --host 0.0.0.0 --port ${PORT:-8000} --no-tunnel"]
