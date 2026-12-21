#!/bin/sh
# Writes requirements.lock from requirements.txt: every package the API needs, the packages they
# need included, at an exact version and with the hashes of their files. Run it after changing
# requirements.txt. The container installs only what it lists, checking each file's hash, and CI
# looks for known vulnerabilities in it.
set -eu
cd "$(dirname "$0")/.."

# pip-tools goes in its own environment, outside the repository, so it is not one of the API's.
# One for each Python version, as it decides which packages are needed.
python="${PYTHON:-.venv/bin/python}"
version="$("$python" -c 'import sys; print("%d.%d" % sys.version_info[:2])')"
tools="${TMPDIR:-/tmp}/ilusia-lock-tools-$version-pip-tools-7.7.0"
if [ ! -x "$tools/bin/pip-compile" ]; then
  "$python" -m venv "$tools"
  "$tools/bin/pip" install --quiet pip-tools==7.7.0
fi
exec "$tools/bin/pip-compile" --quiet --generate-hashes --allow-unsafe --strip-extras \
  --output-file requirements.lock requirements.txt
