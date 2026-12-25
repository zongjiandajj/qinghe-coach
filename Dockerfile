FROM python:3.11-slim-bookworm AS python
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /opt/coach
COPY requirements.txt .
RUN grep -v '^pgserver==' requirements.txt > container.txt && python -m pip install --no-cache-dir --retries 2 --timeout 45 -r container.txt && python -m pip check

FROM postgres:16-bookworm
COPY --from=python /usr/local/ /usr/local/
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 COACH_CONTAINER=1 COACH_HOME=/tmp/coach
WORKDIR /opt/coach
COPY app/ app/
COPY scripts/ scripts/
COPY alembic/ alembic/
COPY alembic.ini .
COPY examples/ examples/
COPY docs/v11/cloud-run.json docs/v11/cloud-run.json
ENTRYPOINT []
USER postgres
EXPOSE 8780
HEALTHCHECK --interval=5s --timeout=3s --start-period=50s --retries=6 CMD ["python","-c","import urllib.request; urllib.request.urlopen('http://127.0.0.1:8780/health',timeout=2)"]
CMD ["python","-m","scripts.showcase"]
