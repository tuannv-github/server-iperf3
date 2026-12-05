FROM python:3.12-slim

# iperf3 = the servers; iproute2 = ss (connections/listen/kill); procps = ps
RUN apt-get update \
 && apt-get install -y --no-install-recommends iperf3 iproute2 procps \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app

ENV IPERF3_DATA=/app/data \
    PYTHONUNBUFFERED=1
VOLUME ["/app/data"]
EXPOSE 8080 8765

# Default: the web console + REST API. The MCP service overrides the command
# (see docker-compose.yml) to run app.mcp_server instead.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8080"]
