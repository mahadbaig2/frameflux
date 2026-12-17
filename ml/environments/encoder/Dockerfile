# Isolated CPU-only Python 3.12 runtime for FrameFlux E.1 semantic encoder spike.
# Keeps PyTorch / OpenCLIP / Transformers outside the core FastAPI .venv.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /workspace

RUN python -m pip install --upgrade pip \
    && python -m pip install --index-url https://download.pytorch.org/whl/cpu torch==2.6.0 torchvision==0.21.0

COPY requirements.txt /tmp/encoder-requirements.txt

RUN python -m pip install -r /tmp/encoder-requirements.txt \
    && python -m pip check \
    && rm -f /tmp/encoder-requirements.txt

RUN python -m pip install opencv-python-headless==4.11.0.86 greenlet aiosqlite pydantic-settings \
    && python -m pip check
