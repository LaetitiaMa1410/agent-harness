# Agent runner image: Copilot CLI + the agent-harness plugin + runner, all at one harness version.
# Used as the ACA Sandbox base image (sandbox egress is default-deny, so everything is baked in) and
# standalone outside GitHub Actions, e.g. by a job service:
#   image <ACR>/agent-harness-runner:v1.0.0, command
#   python3 /opt/agent-harness/runner/run_agent.py plan --issue 42 --actor someone
#   (env COPILOT_GITHUB_TOKEN, GITHUB_TOKEN, GITHUB_REPOSITORY; repo checkout as working directory)
# The ACA job service (infra/terraform/modules/agent-jobs, mcp/) runs runner/job.py instead.
# Consumers add their test dependencies on top (reusable workflow agent-image.yml).
# Built in ACR only (release.yml: `az acr build -f runner/Dockerfile .`); build context = repo root.
FROM node:22-bookworm-slim

ARG COPILOT_CLI_VERSION=latest
ARG GH_CLI_VERSION=2.106.1
ARG HARNESS_VERSION=dev
# gh: run_agent.py comments on issues and opens PRs with it (the job service has no Actions runner).
# The tarball is checked against the release's SHA256 checksums.
RUN apt-get update \
 && apt-get install -y --no-install-recommends git ca-certificates python3 python3-pip python3-venv procps curl \
 && rm -rf /var/lib/apt/lists/* \
 && arch="$(dpkg --print-architecture)" \
 && gh_url="https://github.com/cli/cli/releases/download/v${GH_CLI_VERSION}" \
 && cd /tmp && curl -fsSLO "${gh_url}/gh_${GH_CLI_VERSION}_linux_${arch}.tar.gz" \
 && curl -fsSL "${gh_url}/gh_${GH_CLI_VERSION}_checksums.txt" | grep "_linux_${arch}.tar.gz$" | sha256sum -c - \
 && tar -xzf "gh_${GH_CLI_VERSION}_linux_${arch}.tar.gz" && cd / \
 && install -m 0755 "/tmp/gh_${GH_CLI_VERSION}_linux_${arch}/bin/gh" /usr/local/bin/gh \
 && rm -rf /tmp/gh_* && gh --version \
 && npm install -g "@github/copilot@${COPILOT_CLI_VERSION}" \
 && npm cache clean --force

COPY runner/requirements-*.txt /tmp/
RUN pip3 install --no-cache-dir --break-system-packages pytest==8.4.2 \
      -r /tmp/requirements-obs.txt -r /tmp/requirements-aca.txt -r /tmp/requirements-job.txt \
 && git config --system user.name "agent" && git config --system user.email "agent@sandbox.local" \
 && git config --system --add safe.directory '*'

COPY plugin.json LICENSE /opt/agent-harness/
COPY .github/plugin /opt/agent-harness/.github/plugin
COPY agents /opt/agent-harness/agents
COPY skills /opt/agent-harness/skills
COPY templates /opt/agent-harness/templates
COPY evals /opt/agent-harness/evals
COPY runner /opt/agent-harness/runner

# The sandbox runs the CLI with HOME=/root (runner/aca_sandbox.py).
ENV HOME=/root HARNESS_VERSION=${HARNESS_VERSION}
RUN copilot plugin marketplace add /opt/agent-harness \
 && copilot plugin install agent-harness@agent-harness \
 && copilot plugin list | grep -q agent-harness

WORKDIR /work
