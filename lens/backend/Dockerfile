# Hyperplane LENS API. Works on ARM (Oracle Ampere) and x86.
# The engine core (core/, Rust, standard library only — no downloads): compiled here, only its one library file goes into the image.
FROM rust:1.83-slim-bookworm AS core
WORKDIR /src
COPY core/Cargo.toml core/Cargo.lock ./
COPY core/src ./src
RUN cargo build --release && cp target/release/liblens_core.so /liblens_core.so

FROM python:3.12-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 TZ=Asia/Kolkata
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY --from=core /liblens_core.so /opt/lens/liblens_core.so
COPY app ./app
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*"]
