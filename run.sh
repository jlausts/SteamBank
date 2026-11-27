#!/bin/sh
set -eu
exec sh "$(dirname "$0")/server_app/run.sh"
