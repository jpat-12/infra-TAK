#!/bin/bash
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
#
# custom-module-job.sh — the root half of Marketplace → "Add a custom module".
#
# Run only as the transient unit infratak-custom-module (the broker's fourth fixed
# systemd-run shape, _check_systemd_run), never as a child of the console: a module's
# installer may restart the console. It lives in broker/ so that on a box whose broker runs
# from the root-owned tree (/usr/local/lib/infratak-broker/<commit>/broker/) this script is
# the copy root fetched and verified from GitHub, not one the console can edit.
#
# The console has already cloned the repository (with the operator's token, which never
# reaches this script) into <console state>/custom-modules/<slug>/src and written job.json
# beside it. This script:
#   install  copies that checkout to the module's checkout dir (/opt/<name>/src, root-owned;
#            the last one is kept as src.prev), then runs the repo's install script from it
#   remove   runs the repo's uninstall script (when it names one), then deletes the checkout
# Output goes to /var/log/infratak-custom-module.log; "==> EXIT <code>" is always the last line.
#
# Usage (only via the console): custom-module-job.sh install|remove <slug> <job dir>

set -uo pipefail
umask 022

ACTION="${1:-}"; SLUG="${2:-}"; JOB_DIR="${3:-}"
MARKER_NAME="infratak-custom-module"
# git as root on a checkout that came from elsewhere: no hooks, no fsmonitor, any owner.
GIT=(git -c safe.directory='*' -c core.hooksPath=/dev/null -c core.fsmonitor=false)

finish() { echo "==> EXIT $1"; exit "$1"; }
fail() { echo "==> ERROR $*"; finish 1; }

echo "==> Custom module job: $ACTION $SLUG ($(date -u +%Y-%m-%dT%H:%M:%SZ))"
[ "$(id -u)" -eq 0 ] || fail "must run as root"
case "$ACTION" in install|remove) ;; *) fail "unknown action '$ACTION'" ;; esac
[[ "$SLUG" =~ ^[a-z0-9][a-z0-9-]{0,39}$ ]] || fail "bad module name"
[[ "$JOB_DIR" =~ ^/[A-Za-z0-9._/-]+/custom-modules/${SLUG}$ ]] || fail "bad job folder"
case "$JOB_DIR/" in */../*|*//*) fail "bad job folder" ;; esac
[ -d "$JOB_DIR" ] && [ ! -L "$JOB_DIR" ] || fail "job folder missing: $JOB_DIR"
[ -f "$JOB_DIR/job.json" ] && [ ! -L "$JOB_DIR/job.json" ] || fail "job.json missing"

# job.json is checked again here with the same rules as modules/custom_modules.py: every
# value ends up on a root command line. One value per line (no field may hold a newline).
SPEC="$(python3 -I - "$JOB_DIR/job.json" "$SLUG" <<'PY'
import json, re, sys
d = json.load(open(sys.argv[1]))
slug = sys.argv[2]
assert d.get('slug') == slug, 'slug'
url = d.get('repo_url') or ''
assert re.fullmatch(r'https://github\.com/[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9._-]{1,100}\.git', url), 'repo_url'
rel = re.compile(r'[A-Za-z0-9._][A-Za-z0-9._/-]{0,199}')
def script(v):
    if v is None:
        return ''
    assert isinstance(v, str) and rel.fullmatch(v) and '..' not in v.split('/'), 'script path'
    return v
co = d.get('checkout_dir') or ''
m = re.fullmatch(r'/opt/([a-z0-9][a-z0-9._-]{0,62})/src', co)
assert m and '..' not in co and m.group(1) not in {
    'tak', 'infratak', 'infra-tak', 'takwerx', 'tak-guarddog', 'containerd', 'mediamtx',
    'meshrelay', 'google'} and not m.group(1).startswith('infratak-broker'), 'checkout_dir'
args = d.get('install_args') or []
assert isinstance(args, list) and len(args) <= 30, 'install_args'
for a in args:
    assert isinstance(a, str) and re.fullmatch(r'[A-Za-z0-9@%+=:,./_-]{1,200}', a), 'install_args'
inst = script(d.get('install'))
assert inst, 'install'
print(url); print(co); print(inst); print(script(d.get('uninstall')))
for a in args:
    print(a)
PY
)" || fail "job.json did not pass its checks — nothing changed"
mapfile -t _spec <<<"$SPEC"
REPO_URL="${_spec[0]}"; CHECKOUT="${_spec[1]}"; INSTALL="${_spec[2]}"; UNINSTALL="${_spec[3]:-}"
ARGS=("${_spec[@]:4}")
PARENT="$(dirname "$CHECKOUT")"
MARKER="$CHECKOUT/.git/$MARKER_NAME"

# Is CHECKOUT ours to replace? Yes when this job made it (marker holds the slug), or when it is
# a git checkout of the same repository (an install made by hand before, e.g. CrowdCAD's
# documented `git clone … /opt/crowdcad-tak/src`). Anything else is never touched.
ours() {
    [ -d "$CHECKOUT" ] || return 1
    [ -L "$CHECKOUT" ] && return 1
    if [ -f "$MARKER" ] && [ "$(cat "$MARKER" 2>/dev/null)" = "$SLUG" ]; then return 0; fi
    local origin
    origin="$("${GIT[@]}" -C "$CHECKOUT" remote get-url origin 2>/dev/null || true)"
    origin="${origin%/}"; origin="${origin%.git}"
    [ -n "$origin" ] && [ "$origin" = "${REPO_URL%.git}" ]
}

run_script() {   # run_script <relative path> [args...] — from inside the checkout, as root
    local rel="$1"; shift
    local path="$CHECKOUT/$rel" real
    [ -f "$path" ] || { echo "    $rel is not in the repository"; return 2; }
    real="$(readlink -f "$path")"
    case "$real" in "$CHECKOUT"/*) ;; *) echo "    $rel points outside the repository"; return 2 ;; esac
    ( cd "$CHECKOUT" && bash "$real" "$@" )
}

if [ "$ACTION" = "remove" ]; then
    if ! ours; then
        echo "    $CHECKOUT is not this module's checkout — leaving it alone"
        finish 0
    fi
    if [ -n "$UNINSTALL" ]; then
        echo "==> Running $UNINSTALL"
        run_script "$UNINSTALL"
        rc=$?
        [ "$rc" -eq 0 ] || fail "$UNINSTALL failed (exit $rc) — the checkout is kept at $CHECKOUT"
    fi
    echo "==> Deleting $CHECKOUT"
    rm -rf --one-file-system -- "$CHECKOUT" "$CHECKOUT.prev"
    case "$PARENT" in /opt/infratak-mod-"$SLUG") rmdir -- "$PARENT" 2>/dev/null || true ;; esac
    finish 0
fi

# ── install / update ─────────────────────────────────────────────────────────
SRC="$JOB_DIR/src"
[ -d "$SRC/.git" ] && [ ! -L "$SRC" ] || fail "the console's download is missing ($SRC)"
if [ -e "$CHECKOUT" ] && ! ours; then
    fail "$CHECKOUT already exists and is not a checkout of $REPO_URL — move it aside first; nothing changed"
fi
echo "==> Copying the download to $CHECKOUT"
mkdir -p -- "$PARENT" || fail "could not make $PARENT"
TMP="$(mktemp -d "$PARENT/.src.new.XXXXXX")" || fail "could not make a folder in $PARENT"
# cp -a copies links as links (never follows one out of the download) and keeps modes.
cp -a -- "$SRC/." "$TMP/" || { rm -rf -- "$TMP"; fail "copy failed — nothing changed"; }
chown -R -h root:root -- "$TMP"
chmod 755 -- "$TMP"
echo "$SLUG" > "$TMP/.git/$MARKER_NAME"
"${GIT[@]}" -C "$TMP" remote set-url origin "$REPO_URL" 2>/dev/null || true
if [ -e "$CHECKOUT" ]; then
    rm -rf --one-file-system -- "$CHECKOUT.prev"
    mv -- "$CHECKOUT" "$CHECKOUT.prev" || { rm -rf -- "$TMP"; fail "could not move the old checkout aside"; }
    echo "    previous checkout kept at $CHECKOUT.prev"
fi
mv -- "$TMP" "$CHECKOUT" || fail "could not put the new checkout in place"
echo "    now at $("${GIT[@]}" -C "$CHECKOUT" log -1 --format='%h %s' 2>/dev/null || echo '?')"

echo "==> Running $INSTALL ${ARGS[*]}"
run_script "$INSTALL" "${ARGS[@]}"
rc=$?
[ "$rc" -eq 0 ] || fail "$INSTALL failed (exit $rc) — see the lines above"
echo "==> Done"
finish 0
