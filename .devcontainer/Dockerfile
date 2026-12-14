FROM docker:cli AS dockercli
FROM docker/buildx-bin AS buildxbin
FROM docker/compose-bin AS composebin
FROM bitnami/kubectl AS kubectl
FROM derailed/k9s AS k9s
FROM alpine:3.22 AS helm
# Keep in sync with api/Dockerfile. Official release, pinned and checksummed:
# d3fk/helm only publishes `latest`, and helm v4.2.2 drops trailing newlines
# from post-rendered block scalars.
ARG HELM_VERSION=v4.3.0
ARG HELM_SHA256=86584a54def73570558f66f5111cc53dfed56689637ae32c1201205d494f54fb
RUN wget -qO /tmp/helm.tgz "https://get.helm.sh/helm-${HELM_VERSION}-linux-amd64.tar.gz" && \
    echo "${HELM_SHA256}  /tmp/helm.tgz" | sha256sum -c - && \
    tar -xzf /tmp/helm.tgz -C /tmp && mv /tmp/linux-amd64/helm /helm
# Same image daemons/Dockerfile builds the release binaries with.
FROM golang:1.27.4-trixie AS golang
FROM mcr.microsoft.com/devcontainers/python:3.13-trixie

# Keep in sync with ops/upgrader/Dockerfile
ARG PI_VERSION=0.85.1

COPY --from=k9s /bin/k9s /usr/local/bin/k9s
COPY --from=kubectl /opt/bitnami/kubectl/bin/kubectl /usr/local/bin/kubectl
COPY --from=dockercli /usr/local/bin/docker /usr/local/bin/docker
COPY --from=buildxbin /buildx /usr/libexec/docker/cli-plugins/docker-buildx
COPY --from=composebin /docker-compose /usr/libexec/docker/cli-plugins/docker-compose
COPY --from=helm /helm /usr/local/bin/helm
COPY --from=golang /usr/local/go /usr/local/go

RUN apt-get update -y && \
    apt-get install -y --no-install-recommends \
      neovim \
      btop \
      httpie \
      imagemagick \
      iputils-ping \
      sqlite3 \
      curl \
      wget \
      jq \
      yq \
      pv \
      ca-certificates \
      dnsutils \
      postgresql-client \
      gnupg \
      sox \
      alsa-utils \
      whois && \
    install -m 0755 -d /etc/apt/keyrings && \
    wget -qO- https://dl.google.com/linux/linux_signing_key.pub | gpg --dearmor -o /etc/apt/keyrings/google-chrome.gpg && \
    chmod a+r /etc/apt/keyrings/google-chrome.gpg && \
    echo "deb [arch=amd64 signed-by=/etc/apt/keyrings/google-chrome.gpg] http://dl.google.com/linux/chrome/deb/ stable main" > /etc/apt/sources.list.d/google-chrome.list && \
    apt-get update -y && \
    apt-get install -y --no-install-recommends \
      google-chrome-stable \
      fonts-liberation \
      libu2f-udev && \
    curl -fsSL https://cli.github.com/packages/githubcli-archive-keyring.gpg | gpg --dearmor -o /etc/apt/keyrings/githubcli-archive-keyring.gpg && \
    chmod go+r /etc/apt/keyrings/githubcli-archive-keyring.gpg && \
    echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/githubcli-archive-keyring.gpg] https://cli.github.com/packages stable main" > /etc/apt/sources.list.d/github-cli.list && \
    apt-get update -y && \
    apt-get install -y --no-install-recommends gh && \
    wget -O - https://apt.releases.hashicorp.com/gpg | gpg --dearmor -o /usr/share/keyrings/hashicorp-archive-keyring.gpg && \
    echo "deb [arch=$(dpkg --print-architecture) signed-by=/usr/share/keyrings/hashicorp-archive-keyring.gpg] https://apt.releases.hashicorp.com $(grep -oP '(?<=UBUNTU_CODENAME=).*' /etc/os-release || lsb_release -cs) main" | tee /etc/apt/sources.list.d/hashicorp.list && \
    sudo apt update && apt install terraform && \
    curl -fsSL https://deb.nodesource.com/gpgkey/nodesource-repo.gpg.key | gpg --dearmor -o /etc/apt/keyrings/nodesource.gpg && \
    echo "deb [signed-by=/etc/apt/keyrings/nodesource.gpg] https://deb.nodesource.com/node_24.x nodistro main" > /etc/apt/sources.list.d/nodesource.list && \
    apt-get update -y && \
    apt-get install -y --no-install-recommends nodejs && \
    rm -rf /var/lib/apt/lists/*
# AMD publishes no Debian suite; its Debian 13 instructions use the noble repo.
ARG ROCM_VERSION=7.2.4
RUN wget -qO- https://repo.radeon.com/rocm/rocm.gpg.key | gpg --dearmor -o /etc/apt/keyrings/rocm.gpg && \
    echo "deb [arch=amd64 signed-by=/etc/apt/keyrings/rocm.gpg] https://repo.radeon.com/rocm/apt/${ROCM_VERSION} noble main" > /etc/apt/sources.list.d/rocm.list && \
    printf 'Package: *\nPin: release o=repo.radeon.com\nPin-Priority: 600\n' > /etc/apt/preferences.d/rocm-pin-600 && \
    apt-get update -y && \
    apt-get install -y --no-install-recommends \
      rocm-hip-runtime \
      rocm-hip-runtime-dev \
      rocminfo \
      rocm-smi-lib && \
    rm -rf /var/lib/apt/lists/*
RUN groupadd --gid 968 -f docker && usermod -aG docker vscode
RUN npm i -g @openai/codex
RUN npm i -g @qwen-code/qwen-code@latest
RUN npm i -g @fission-ai/openspec@latest
RUN npm i -g "@earendil-works/pi-coding-agent@${PI_VERSION}"
RUN mkdir -p /workspace/src && chown -R vscode:vscode /workspace

RUN printf 'export PATH=/usr/local/go/bin:$HOME/go/bin:$PATH\n' \
      > /etc/profile.d/10-golang.sh

ENV LANG="en_US.UTF-8"
ENV PATH=/home/vscode/.local/bin:/usr/local/go/bin:/home/vscode/go/bin:/opt/rocm/bin:$PATH
ENV COLORTERM=truecolor
ENV DOCKER_BUILDKIT=1
# https://opencode.ai/docs/tools/#websearch
ENV OPENCODE_ENABLE_EXA=1

USER vscode
WORKDIR /workspace/src
RUN mkdir -p ~/.local/bin ~/.ssh ~/.docker ~/.config/k9s
RUN chmod 700 ~/.ssh ~/.docker
COPY --chown=vscode:vscode .devcontainer/views.yaml /home/vscode/.config/k9s/views.yaml
RUN ssh-keyscan github.com >> ~/.ssh/known_hosts
RUN echo '' >> ~/.bashrc && \
    echo '# Export individual PG* vars from CAELUS_DATABASE_URL' >> ~/.bashrc && \
    echo 'eval $(echo $CAELUS_DATABASE_URL | awk -F'"'"'[/:@]'"'"' '"'"'{' >> ~/.bashrc && \
    echo '  print "export PGUSER="$4' >> ~/.bashrc && \
    echo '  print "export PGPASSWORD="$5' >> ~/.bashrc && \
    echo '  print "export PGHOST="$6' >> ~/.bashrc && \
    echo '  print "export PGPORT="$7' >> ~/.bashrc && \
    echo '  print "export PGDATABASE="$8' >> ~/.bashrc && \
    echo '}'"'"')' >> ~/.bashrc

RUN curl -LsSf https://astral.sh/uv/install.sh | sh
ARG ANSIBLE_CORE_VERSION=2.22.0
RUN uv tool install "ansible-core==${ANSIBLE_CORE_VERSION}"
RUN curl -fsSL https://claude.ai/install.sh | bash
RUN curl -fsSL https://opencode.ai/v2/install | bash
RUN curl -fsSL https://ampcode.com/install.sh | bash

EXPOSE 8000 5173
CMD ["sleep", "infinity"]
