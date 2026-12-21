# The migrate server as one container. It runs no Docker daemon of its own: it talks to
# the host's through the mounted /var/run/docker.sock. docs/deploy.md has the run line.
FROM docker:29-cli AS dockercli

FROM python:3.12-slim

# git: OpenUpgrade checkouts in the cache. The docker CLI alone, no daemon.
RUN apt-get update \
    && apt-get install -y --no-install-recommends git ca-certificates \
    && rm -rf /var/lib/apt/lists/*
COPY --from=dockercli /usr/local/bin/docker /usr/local/bin/docker

WORKDIR /src
COPY pyproject.toml README.md LICENSE ./
COPY odoo_open_migrate ./odoo_open_migrate
RUN pip install --no-cache-dir . && rm -rf /src

# A fixed uid, so the host folders can be given to it (chown 10001:10001). The docker
# socket's group is added at run time: --group-add <gid of /var/run/docker.sock>.
RUN useradd --uid 10001 --user-group --home-dir /home/oom --create-home oom \
    && mkdir -p /var/lib/oom/jobs /var/lib/oom/cache \
    && chown -R oom:oom /var/lib/oom
USER oom
WORKDIR /home/oom

ARG GIT_SHA=""
ENV OOM_GIT_SHA=${GIT_SHA} \
    OOM_CACHE_DIR=/var/lib/oom/cache \
    PYTHONUNBUFFERED=1

EXPOSE 8070
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8070/api/health', timeout=4)"]
CMD ["python", "-m", "odoo_open_migrate", "serve", "--host", "0.0.0.0", "--port", "8070", "--jobs", "/var/lib/oom/jobs"]
