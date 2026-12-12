# Hyperplane LENS API. Works on ARM (Oracle Ampere) and x86.
# The engine core (core/, Rust, standard library only — no downloads): compiled here, only its one library file goes into the image.
FROM rust:1.83-slim-bookworm AS core
WORKDIR /src
COPY core/Cargo.toml core/Cargo.lock ./
COPY core/src ./src
RUN cargo build --release && cp target/release/liblens_core.so /liblens_core.so

FROM python:3.12-slim-bookworm AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 TZ=Asia/Kolkata
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY --from=core /liblens_core.so /opt/lens/liblens_core.so
COPY app ./app

# lens-login (2026-12-12, owner: "auto login for Flattrade and Shoonya … Selenium"): the same code + a browser, only for the brokers' own sign-in
# pages — kept out of the main image (lens-api / live / engine / worker stay small)
FROM base AS login
RUN apt-get update && apt-get install -y --no-install-recommends chromium chromium-driver fonts-liberation && rm -rf /var/lib/apt/lists/* \
    && pip install --no-cache-dir "selenium>=4.20,<5"
CMD ["python", "-m", "app.live.autologin"]

FROM base AS app
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*"]
