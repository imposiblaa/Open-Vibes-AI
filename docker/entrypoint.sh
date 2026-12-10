#!/bin/sh
# First run: put example project files in /data. Then run `openvibes <args>` on
# /data/$OPENVIBES_PROJECT (default openvibes.toml); `ui` gets the server flags.
set -e
cd "$OPENVIBES_DATA"
PROJECT="${OPENVIBES_PROJECT:-openvibes.toml}"
if [ ! -f "$PROJECT" ]; then
  echo "no $PROJECT in $OPENVIBES_DATA yet: writing the example project files"
  openvibes init "$OPENVIBES_DATA"
fi
if [ "$1" = "ui" ]; then
  exec openvibes -c "$PROJECT" ui --host 0.0.0.0 --port "$OPENVIBES_PORT" --workers "$OPENVIBES_WORKERS" --no-browser
fi
exec openvibes -c "$PROJECT" "$@"
