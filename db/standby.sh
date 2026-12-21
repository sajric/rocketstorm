#!/bin/sh
set -eu
: "${REPLICATION_PASSWORD:?Run start.ps1 to generate the replication password}"
# The standby lives on its own empty tmpfs. Never modify a primary volume.
install -d -m 700 -o postgres -g postgres "$PGDATA"
export PGPASSFILE=/var/lib/postgresql/data/stream.pass
umask 077
printf 'db:5432:replication:rocket_stream:%s\n' "$REPLICATION_PASSWORD" > "$PGPASSFILE"
chown postgres:postgres "$PGPASSFILE"
unset REPLICATION_PASSWORD
gosu postgres pg_basebackup -d "host=db port=5432 user=rocket_stream application_name=rocket_replica passfile=$PGPASSFILE" -D "$PGDATA" -X stream -R -c fast -w
exec gosu postgres postgres -D "$PGDATA" -c hot_standby=on -c hba_file=/etc/rocket.hba
