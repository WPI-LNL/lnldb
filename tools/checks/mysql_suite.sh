#!/bin/sh
# Run the test suite on a MariaDB on this machine from inside a Linux container, with Debian's MySQL driver, as the
# server and CI have. On a Mac, Homebrew's driver crashes test processes now and then (docs/develop/contribute.rst).
#
#     tools/checks/mysql_suite.sh [port] [test arguments...]
#
# The port is the MariaDB's on this machine (3307 if not given); the arguments go to manage.py test, such as
# --parallel 8 or an app's name. It copies this checkout into the container, so files the tests write stay there.
port=3307
case "$1" in [0-9]*) port=$1; shift ;; esac
root=$(cd "$(dirname "$0")/../.." && pwd)
exec docker run --rm -v "$root":/src:ro -e DATABASE_URL="mysql://root@host.docker.internal:$port/lnldb" \
    python:3.12-slim sh -c '
set -e
apt-get update -qq >/dev/null
apt-get install -y -qq mariadb-client pkg-config gcc default-libmysqlclient-dev libcairo2 libpango-1.0-0 \
    libpangoft2-1.0-0 libpangocairo-1.0-0 libharfbuzz0b libharfbuzz-subset0 libgdk-pixbuf-2.0-0 shared-mime-info \
    >/dev/null 2>&1
mkdir -p /app/runtime
cd /src && tar --exclude=./venv --exclude=./.venv --exclude=./runtime --exclude=./default.sqlite3 -cf - . | tar -C /app -xf -
cd /app
pip install -q --root-user-action=ignore -r requirements_server.txt -r requirements.txt tblib >/dev/null 2>&1
python manage.py test --noinput "$@"
' sh "$@"
