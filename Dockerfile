FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# Node 22 is required by the Baileys adapter (package.json: >=20.6.0).
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl gnupg fonts-dejavu-core unar \
    && curl -fsSL https://deb.nodesource.com/setup_22.x | bash - \
    && apt-get install -y --no-install-recommends nodejs \
    && node --version \
    && python --version \
    && apt-get purge -y --auto-remove curl gnupg \
    && rm -rf /var/lib/apt/lists/*

# Install the existing, pinned Python dependencies without changing the app.
COPY requirements.txt ./requirements.txt
RUN python -m pip install --upgrade pip \
    && python -m pip install -r requirements.txt

# Install the Baileys adapter exactly from its committed lockfile.
COPY adapters/baileys/package.json adapters/baileys/package-lock.json ./adapters/baileys/
RUN npm --prefix adapters/baileys ci --omit=dev

# Copy application source only. Runtime data and credentials are excluded by .dockerignore.
COPY . .

RUN chmod +x /app/start.sh \
    && mkdir -p /app/storage/uploads /app/storage/chroma /app/adapters/baileys/auth

EXPOSE 8000

CMD ["/app/start.sh"]