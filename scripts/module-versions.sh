#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# infra-TAK — TAK Infrastructure Platform
# Copyright (C) 2026 Andreas Johansson (TAKWERX)
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU Affero General Public License as published
# by the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU Affero General Public License for more details.
#
# You should have received a copy of the GNU Affero General Public License
# along with this program.  If not, see <https://www.gnu.org/licenses/>.

# Prints the version of every add-on module on this server: the ones that infra-TAK's own version
# page doesn't list, because they were installed by hand or as a custom module. Changes nothing.
#
#   sudo bash scripts/module-versions.sh              # a table to read
#   sudo bash scripts/module-versions.sh --markdown   # rows to paste into your module list
#
# INFRATAK_SCAN_ROOT points it at a copy of a server's files (used by the tests).

set -euo pipefail

FORMAT=table
case "${1:-}" in
    "") ;;
    --markdown) FORMAT=markdown ;;
    *) echo "Usage: $0 [--markdown]" >&2; exit 2 ;;
esac
ROOT="${INFRATAK_SCAN_ROOT:-}"

row() {
    # A version is one short word. Anything else in the file is not printed.
    local version="$2"
    [[ "$version" =~ ^[0-9A-Za-z][0-9A-Za-z.+_-]{0,39}$ ]] || version="unknown"
    if [ "$FORMAT" = markdown ]; then
        # shellcheck disable=SC2016  # the backticks are Markdown
        printf '| %s | %s | `%s` |\n' "$1" "$version" "$3"
    else
        printf '%-28s %-18s %s\n' "$1" "$version" "$3"
    fi
}

first_word() { head -n 1 "$1" 2>/dev/null | tr -d '[:space:]' || true; }

console=""
unit="$ROOT/etc/systemd/system/takwerx-console.service"
if [ -r "$unit" ]; then
    console="$(sed -n 's/^WorkingDirectory=//p' "$unit" | head -n 1 | tr -d '[:space:]')"
fi

if [ "$FORMAT" = markdown ]; then
    printf '| Module | Version | Where |\n|---|---|---|\n'
else
    printf '%-28s %-18s %s\n' MODULE VERSION WHERE
fi

if [ -n "$console" ] && [ -r "$ROOT$console/app.py" ]; then
    row "infra-TAK" "$(sed -nE 's/^VERSION *= *"([^"]+)".*/\1/p' "$ROOT$console/app.py" | head -n 1)" "$console"
else
    echo "Console folder not found or not readable (run with sudo)." >&2
fi

shopt -s nullglob
# Modules that run on their own, each in a folder with a VERSION file.
for f in "$ROOT"/opt/infratak-mod-*/src/VERSION "$ROOT"/opt/*/app/VERSION "$ROOT"/opt/*/VERSION; do
    where="$(dirname "$f")"; where="${where#"$ROOT"}"
    [ "$where" = "$console" ] && continue
    name="${where#/opt/}"; name="${name%%/*}"
    row "${name#infratak-mod-}" "$(first_word "$f")" "$where"
done

# Modules that put a file into the console folder.
if [ -n "$console" ]; then
    for f in "$ROOT$console"/*.py; do
        [ "$(basename "$f")" = app.py ] && continue
        version="$(sed -nE "s/^(MODULE_VERSION|__version__) *= *['\"]([^'\"]+)['\"].*/\2/p" "$f" | head -n 1)"
        [ -n "$version" ] && row "$(basename "$f" .py)" "$version" "$console/$(basename "$f")"
    done
fi
exit 0
