FROM python:3.12-slim
# Sin dependencias externas: solo la biblioteca estándar de Python.
RUN apt-get update && apt-get install -y --no-install-recommends iputils-ping ca-certificates tzdata \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --system --home /var/lib/vigia vigia && mkdir -p /var/lib/vigia && chown vigia /var/lib/vigia
ENV TZ=Europe/Madrid PYTHONUNBUFFERED=1
WORKDIR /opt/vigia
COPY vigia ./vigia
USER vigia
EXPOSE 8088
HEALTHCHECK --interval=60s --timeout=5s CMD python3 -c "import urllib.request,ssl;urllib.request.urlopen('http://127.0.0.1:8088/health',timeout=4)" || exit 1
CMD ["python3", "-m", "vigia", "run", "--config", "/etc/vigia/config.json"]

