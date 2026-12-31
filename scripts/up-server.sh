#!/bin/sh
# Builds and starts the backups API on the server. The Infisical keys come from the server's key
# file, the one the Ilusia container uses (~/ilusia/infisical.env by default), and only reach the
# container as secrets. The backups go to the folder the Ilusia container uses, ~/ilusia/backups.
set -eu
cd "$(dirname "$0")/.."

KEYS="${INFISICAL_KEYS:-$HOME/ilusia/infisical.env}"
if [ ! -r "$KEYS" ]; then
  echo "Falta el archivo con la llave de Infisical: $KEYS" >&2
  exit 1
fi
set -a
. "$KEYS"
set +a

BACKUP_FOLDER="${BACKUP_FOLDER:-$HOME/ilusia/backups}"
if [ ! -d "$BACKUP_FOLDER" ]; then
  echo "Falta la carpeta de respaldos: $BACKUP_FOLDER" >&2
  exit 1
fi
export BACKUP_FOLDER

KIRI="${KIRI:-kiri}"
# The other three APIs share the «apis» project: they are not orphans of this one.
export COMPOSE_IGNORE_ORPHANS=true
"$KIRI" compose -f compose.yaml -f compose.server.yaml build

# Until now each API was its own Compose project, named like its repository. Its container has
# the same fixed name, so it is removed once the new image is built, just before starting it,
# with that project's network.
old="$("$KIRI" ps -aq --filter label=com.docker.compose.project=ilusia-backups-api)"
[ -z "$old" ] || "$KIRI" rm -f $old
"$KIRI" network rm ilusia-backups-api_default >/dev/null 2>&1 || true

exec "$KIRI" compose -f compose.yaml -f compose.server.yaml up -d "$@"
