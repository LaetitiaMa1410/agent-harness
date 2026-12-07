# Hosted MCP server of the job service (streamable HTTP on :8000/mcp, Entra bearer auth).
# Built in ACR only: az acr build -f mcp/Dockerfile -t agent-harness-mcp:vX.Y.Z .   (context = repo root)
# Deployed by infra/terraform/modules/agent-jobs-mcp; settings in mcp/README.md.
FROM python:3.12-slim

ARG HARNESS_VERSION=dev
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 AGENT_HARNESS_BUILD=${HARNESS_VERSION}

COPY mcp/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt && rm /tmp/requirements.txt \
 && useradd --create-home --uid 10001 mcp

WORKDIR /opt/agent-harness
COPY runner/github_app.py runner/
COPY mcp/agent_jobs.py mcp/entra_auth.py mcp/server.py mcp/

USER 10001
EXPOSE 8000
CMD ["python", "mcp/server.py", "--http", "--host", "0.0.0.0", "--port", "8000"]
