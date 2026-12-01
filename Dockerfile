# PostMortem 2.0 on Hugging Face Spaces (Docker SDK), the backup to Render.
# Build, environment and start command mirror render.yaml.
FROM python:3.12.7-slim

# Same uv version as render.yaml's buildCommand, installed into the system Python.
RUN pip install --no-cache-dir uv==0.12.17

# Spaces runs the container as a non-root user with UID 1000.
RUN useradd -m -u 1000 user
USER user
# UV_PYTHON_DOWNLOADS=never: use this image's Python 3.12.7 (Render: PYTHON_VERSION 3.12.7).
# The .venv comes first on PATH, so `uvicorn` below is the project's own and
# sys.executable is the .venv's Python.
ENV HOME=/home/user \
    UV_PYTHON_DOWNLOADS=never \
    POSTMORTEM_CACHE_DB=/tmp/postmortem-cache.db \
    PATH=/home/user/app/.venv/bin:$PATH
WORKDIR /home/user/app

COPY --chown=user . .
# Runtime dependencies only, exactly as locked. pip is one of them (pyproject.toml), so
# the resolver worker's `sys.executable -m pip` works inside the .venv, as on Render.
RUN uv sync --frozen --no-dev

EXPOSE 7860
# --proxy-headers / --forwarded-allow-ips: the Spaces proxy sets X-Forwarded-For, so the
# per-address rate limit on /operations sees the visitor, not the proxy.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "7860", "--proxy-headers", "--forwarded-allow-ips", "*"]