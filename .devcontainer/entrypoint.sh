#!/bin/sh
# The container's own Docker daemon. It only starts under Sysbox; on CI's plain
# runc it fails, and nothing there needs it.
#
# Its networks must not use Docker's defaults (172.17.0.0/16 and up): those are
# the host daemon's too, and an inner docker0 at 172.17.0.1 would shadow the
# host's, breaking the DNS this container forwards there.
#
# The subshell detaches it from this script, which execs into the CMD (sleep)
# and would never reap it: as an orphan it goes to tini (init: true) instead.
if [ "$(id -u)" = 0 ]; then
    # /run survives a container restart, and a stale pid file whose PID another
    # process holds at boot makes dockerd refuse to start.
    rm -f /var/run/docker.pid /var/run/docker/containerd/containerd.pid
    (dockerd \
        --bip 10.210.0.1/16 \
        --default-address-pool base=10.211.0.0/16,size=24 \
        >/var/log/dockerd.log 2>&1 &)
fi
exec "$@"
