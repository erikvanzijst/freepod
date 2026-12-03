#!/bin/bash
# Moves a PostgreSQL 17 cluster kept at the volume root (chart <= 0.2.x) to
# 18/docker, where the PostgreSQL 18 image keeps it. A no-op on any other volume.
set -euo pipefail

root=/var/lib/postgresql
old=$root/17/docker
new=$root/18/docker
marker=$root/18/upgraded-from-17

as_postgres() { gosu postgres "$@"; }

if [ -e "$marker" ]; then
  # postmaster.opts is removed after the upgrade, so it reappears only once the
  # upgraded cluster has served: the old cluster is no rollback after that.
  if [ -d "$root/17" ] && [ -e "$new/postmaster.opts" ]; then
    echo "Removing the PostgreSQL 17 cluster left over from the upgrade"
    rm -rf "$root/17"
  fi
  exit 0
fi

if [ -s "$root/PG_VERSION" ]; then
  version=$(cat "$root/PG_VERSION")
  if [ "$version" != 17 ]; then
    echo "PostgreSQL $version data at the volume root; only 17 is upgraded" >&2
    exit 1
  fi
  echo "Moving the PostgreSQL 17 cluster to $old"
  mkdir -p "$old"
  chown postgres:postgres "$root/17" "$old"
  chmod 700 "$old"
  shopt -s dotglob nullglob
  for entry in "$root"/*; do
    case "${entry##*/}" in
      17|18|lost+found|PG_VERSION) ;;
      *) mv "$entry" "$old/" ;;
    esac
  done
  # Last, so an interrupted move is resumed by the check above.
  mv "$root/PG_VERSION" "$old/"
fi

[ -s "$old/PG_VERSION" ] || exit 0

if [ -d "$root/18" ]; then
  # An interrupted earlier attempt. The new cluster never served, so the old
  # one is intact once pg_upgrade's rename of its control file is undone.
  echo "Discarding an unfinished upgrade"
  if [ -e "$old/global/pg_control.old" ] && [ ! -e "$old/global/pg_control" ]; then
    mv "$old/global/pg_control.old" "$old/global/pg_control"
  fi
  rm -rf "$root/18"
fi

mkdir -p "$new"
chown postgres:postgres "$root/18" "$new"
chmod 700 "$new"
cd /tmp

# pg_upgrade needs a cleanly shut down cluster, and the old pod may have been
# killed while clients were still connected.
as_postgres "$PGBINOLD/pg_ctl" -D "$old" -o "-c listen_addresses=''" -w -t 300 start
as_postgres "$PGBINOLD/pg_ctl" -D "$old" -m fast -w -t 300 stop

# 17 initialized without data checksums and pg_upgrade requires a match.
as_postgres "$PGBINNEW/initdb" -D "$new" --username="$POSTGRES_USER" --no-data-checksums
as_postgres "$PGBINNEW/pg_upgrade" --link \
  -b "$PGBINOLD" -B "$PGBINNEW" -d "$old" -D "$new" --username="$POSTGRES_USER"

# initdb's default allows local connections only.
cp -p "$old/pg_hba.conf" "$new/pg_hba.conf"
rm -f "$new/postmaster.opts"
touch "$marker"
echo "Upgraded PostgreSQL 17 to 18"
