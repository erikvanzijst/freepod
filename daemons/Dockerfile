# syntax=docker/dockerfile:1
#
# Every platform Go daemon, one binary per daemons/<name>/ at /<name>, on scratch.
# No ENTRYPOINT or CMD: each consumer names the binary it runs. All are static but
# volume-exporter, which loads Ceph's client libraries.
#
# Immutable version tag from VERSION, never re-pushed: each consumer pins its
# own version in Terraform, and rolling back means pointing it at an earlier one.
FROM golang:1.27.4-trixie AS build

# Ceph's client libraries, at the storage cluster's version. Keep in sync with
# .devcontainer/Dockerfile; what to do at a Ceph upgrade is in
# volume-exporter/README.md.
ARG CEPH_VERSION=20.2.5-pve1
ARG PROXMOX_KEY_SHA256=136673be77aba35dcce385b28737689ad64fd785a797e57897589aed08db6e45
RUN curl -fsSLo /usr/share/keyrings/proxmox.gpg https://enterprise.proxmox.com/debian/proxmox-archive-keyring-trixie.gpg && \
    echo "${PROXMOX_KEY_SHA256}  /usr/share/keyrings/proxmox.gpg" | sha256sum -c - && \
    echo "deb [arch=amd64 signed-by=/usr/share/keyrings/proxmox.gpg] http://download.proxmox.com/debian/ceph-tentacle trixie no-subscription" > /etc/apt/sources.list.d/ceph.list && \
    apt-get update && \
    apt-get upgrade -y && \
    apt-get install -y --no-install-recommends \
      "librados-dev=${CEPH_VERSION}" \
      "librbd-dev=${CEPH_VERSION}" && \
    rm -rf /var/lib/apt/lists/*

# Each daemon is its own module and builds against its own go.mod; go.work is
# for editors only.
ENV GOWORK=off CGO_ENABLED=0

WORKDIR /src
COPY --parents */go.mod */go.sum ./
RUN for mod in */go.mod; do (cd "$(dirname "$mod")" && go mod download) || exit 1; done
COPY . .

# -s -w drops the symbol table and DWARF, which nothing in the pod can read.
RUN mkdir /out && for mod in */go.mod; do \
      d=$(dirname "$mod"); cgo=0; \
      [ "$d" = volume-exporter ] && cgo=1; \
      (cd "$d" && CGO_ENABLED=$cgo go build -trimpath -ldflags="-s -w" -o "/out/$d" .) || exit 1; \
    done

# The libraries volume-exporter loads, and the records an image scan needs to
# report on them: the Debian release, and each library's package. Without the
# records a scan passes over the libraries silently.
RUN set -eu; mkdir -p /libs/etc /libs/usr/lib /libs/var/lib/dpkg/status.d; \
    ldd /out/volume-exporter > /tmp/ldd; \
    if grep "not found" /tmp/ldd; then exit 1; fi; \
    for lib in $(grep -oE '/[^ ]+' /tmp/ldd | sort -u); do \
      cp -L --parents "$lib" /libs; \
      pkg=$(dpkg-query -S "$(realpath "$lib")" | head -n1 | cut -d: -f1); \
      [ -n "$pkg" ]; \
      dpkg-query -s "$pkg" > "/libs/var/lib/dpkg/status.d/$pkg"; \
    done; \
    cp /etc/debian_version /libs/etc/; \
    cp /usr/lib/os-release /libs/usr/lib/

FROM scratch
# For daemons that call out over HTTPS (app-auth's broker to Keycloak).
COPY --from=build /etc/ssl/certs/ca-certificates.crt /etc/ssl/certs/
COPY --from=build /libs/ /
COPY --from=build /out/ /

USER 65534:65534
