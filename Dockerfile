# The hosted service (Week 17, ADR-017). Ubuntu 24.04 on purpose: its Tesseract is 5.3.4, the version the OCR reader was
# measured with (slips/RESULTS.md); another base would change the engine under the measured results.
FROM ubuntu:24.04

ENV DEBIAN_FRONTEND=noninteractive PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
RUN apt-get update \
 && apt-get install -y --no-install-recommends python3 python3-venv tesseract-ocr tesseract-ocr-eng ca-certificates \
 && rm -rf /var/lib/apt/lists/* \
 && tesseract --version 2>&1 | head -1 | grep -q "tesseract 5.3.4"      # fail the build if the engine moved

WORKDIR /app
COPY requirements.txt .
RUN python3 -m venv /venv && /venv/bin/pip install --no-cache-dir -r requirements.txt
COPY . .

# Data lives on the volume (fly.toml mounts it at /data); the image itself holds no application or image.
ENV PATH=/venv/bin:$PATH \
    LOANPRECHECK_AUTH=required \
    LOANPRECHECK_DB=/data/applications.sqlite \
    LOANPRECHECK_RUNS=/data/precheck_runs.sqlite \
    LOANPRECHECK_IMAGES=/data/documents
RUN useradd --system --uid 10001 --user-group app && mkdir -p /data /app/logs && chown -R app:app /data /app/logs

# The volume is mounted owned by root: take it for the app user, then drop root for good (setpriv, util-linux).
EXPOSE 8080
CMD ["sh", "-c", "chown app:app /data && exec setpriv --reuid=app --regid=app --init-groups uvicorn --factory precheck.api:create_app --host 0.0.0.0 --port 8080 --proxy-headers --forwarded-allow-ips '*'"]
