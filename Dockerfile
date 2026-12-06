# Single-container image for a live demo (Render, Fly.io, Hugging Face Spaces...).
# Builds the React app, installs the API, downloads the held-out datasets, and
# serves everything from one FastAPI process with the simulated fleet running.

FROM node:22-alpine AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim
# MALLOC_ARENA_MAX keeps glibc from holding freed memory per thread (fits 512 MB hosts).
ENV PYTHONUNBUFFERED=1 OPSPULSE_DEMO=1 MALLOC_ARENA_MAX=2
WORKDIR /app
COPY backend/requirements.txt backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt
COPY backend backend
COPY models models
RUN cd backend && python -m scripts.download_data --eval-only
COPY --from=web /web/dist /app/frontend/dist
WORKDIR /app/backend
EXPOSE 8000
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
