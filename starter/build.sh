#!/usr/bin/env bash
# Rebuild starter/starter.jar after changing Starter.java. Needs a JDK, version 9 to 21 or so.
# The result is kept in the repo, so nobody needs Java to build the app.
set -euo pipefail
cd "$(dirname "$0")"
work=$(mktemp -d)
javac --release 8 -encoding UTF-8 -Xlint:-options -d "$work" packstudio/Starter.java
printf 'Main-Class: packstudio.Starter\n' > "$work/manifest"
jar cfm starter.jar "$work/manifest" -C "$work" packstudio
echo "Built starter/starter.jar"
