# Streamlit front desk (demo 3). Build context: session-5/
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 MCP_DATA_DIR=/app/data
WORKDIR /app

COPY demo3_receptionist/docker/requirements-mcp.txt demo3_receptionist/docker/requirements-app.txt /tmp/
RUN pip install --no-cache-dir -r /tmp/requirements-app.txt

COPY common/ common/
COPY demo2_auth_roles/ demo2_auth_roles/
COPY demo3_receptionist/ demo3_receptionist/

RUN useradd --create-home --uid 1000 app && mkdir -p /app/data && chown app:app /app/data
USER app

EXPOSE 8501
HEALTHCHECK --interval=10s --timeout=3s --start-period=10s --retries=5 \
  CMD python -c "import httpx,sys; sys.exit(0 if httpx.get('http://127.0.0.1:8501/_stcore/health', timeout=2).status_code == 200 else 1)"

CMD ["streamlit", "run", "demo3_receptionist/app.py", "--server.address=0.0.0.0", "--server.port=8501", "--server.headless=true", "--browser.gatherUsageStats=false"]
