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

exec "${KIRI:-kiri}" compose -f compose.yaml -f compose.server.yaml up -d --build "$@"
