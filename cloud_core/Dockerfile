FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
RUN pip install --no-cache-dir aiohttp==3.10.* \
 && useradd -r -u 10001 jarvis && mkdir -p /data /app && chown jarvis /data
WORKDIR /app
COPY __init__.py server.py /app/cloud_core/
COPY static /app/cloud_core/static
USER jarvis
EXPOSE 8787
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8787/health', timeout=4)"
CMD ["python", "-m", "cloud_core.server"]
