# Stage 1: Build Frontend (React + TypeScript + Tailwind CSS)
FROM node:22-alpine AS frontend-builder
WORKDIR /app

COPY package.json package-lock.json ./
RUN npm ci

COPY tsconfig.json vite.config.ts postcss.config.js tailwind.config.js ./
COPY src/client ./src/client

ARG VITE_SUPABASE_URL=""
ARG VITE_SUPABASE_ANON_KEY=""
ARG VITE_SUPABASE_PUBLISHABLE_KEY=""
ARG VITE_GOOGLE_API_KEY=""
ARG VITE_GOOGLE_APP_ID=""
ENV VITE_SUPABASE_URL=$VITE_SUPABASE_URL
ENV VITE_SUPABASE_ANON_KEY=$VITE_SUPABASE_ANON_KEY
ENV VITE_SUPABASE_PUBLISHABLE_KEY=$VITE_SUPABASE_PUBLISHABLE_KEY
ENV VITE_GOOGLE_API_KEY=$VITE_GOOGLE_API_KEY
ENV VITE_GOOGLE_APP_ID=$VITE_GOOGLE_APP_ID

RUN npm run build

# Stage 2: Production Runtime (Python 3.12 + FFmpeg + gosu, Non-Root UID 1000 runtime)
FROM python:3.12-slim AS runtime
WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    APP_ENV=production \
    PORT=8000 \
    MEDIA_WORKSPACE_DIR=/app/workspace \
    MEDIA_DATA_DIR=/app/data \
    FORWARDED_ALLOW_IPS=127.0.0.1,::1

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        ffmpeg \
        gosu \
        libgomp1 \
        fontconfig \
        fonts-noto-core \
        fonts-noto-cjk \
    && fc-cache -fv \
    && rm -rf /var/lib/apt/lists/* \
    && ffmpeg -version \
    && gosu nobody true

COPY backend/requirements.txt ./backend/requirements.txt
RUN python -m venv /opt/venv \
    && /opt/venv/bin/pip install --no-cache-dir --upgrade pip \
    && /opt/venv/bin/pip install --no-cache-dir -r backend/requirements.txt

ENV PATH="/opt/venv/bin:$PATH"

RUN groupadd -g 1000 appgroup \
    && useradd -u 1000 -g 1000 -m -s /bin/sh appuser \
    && mkdir -p /app/workspace /app/data /app/storage

COPY backend ./backend
COPY deploy/paas/start.sh ./deploy/paas/start.sh
COPY --from=frontend-builder /app/dist ./dist

RUN sed -i 's/\r$//' /app/deploy/paas/start.sh \
    && chmod +x /app/deploy/paas/start.sh \
    && chown -R 1000:1000 /app /app/workspace /app/data /app/storage

EXPOSE 8000

ENTRYPOINT ["/app/deploy/paas/start.sh"]
