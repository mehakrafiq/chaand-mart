# Start from a slim Python 3.12 base image.
FROM python:3.12-slim

# Bring in the uv package manager binaries from its official image.
COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

# Use the Python already in this image (don't let uv download its own),
# compile to bytecode for faster startup, and copy packages into the venv.
ENV UV_PYTHON_DOWNLOADS=0 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy

# Create a normal (non-root) user with id 1000 and a home directory.
RUN useradd --create-home --uid 1000 appuser

# Do all work inside /app, and let the non-root user own it so the
# app can write files there (exchange_requests.csv, chat_logs, ...).
WORKDIR /app
RUN chown 1000:1000 /app

# Install the exact libraries from pyproject.toml / uv.lock (frozen, no
# changes to the lockfile). Only the dependency files are copied first so
# this layer is cached and reused when just the app code changes.
COPY --chown=1000:1000 pyproject.toml uv.lock ./
RUN uv sync --frozen --no-install-project --no-cache

# Copy the rest of the app in, owned by the non-root user.
COPY --chown=1000:1000 . .

# Put the virtual environment's tools (streamlit) on PATH.
ENV PATH="/app/.venv/bin:$PATH"

# Switch to the non-root user for everything that follows.
USER 1000

# The app serves on port 8501.
EXPOSE 8501

# Launch Streamlit, reachable from outside the container.
CMD ["streamlit", "run", "app.py", "--server.port=8501", "--server.address=0.0.0.0"]
