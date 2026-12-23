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

"""scripts/module-versions.sh lists add-on modules from a made-up copy of a server's files."""
import os
import subprocess
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / 'scripts' / 'module-versions.sh'


def _put(root, path, text):
    f = root / path.lstrip('/')
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(text)


def _run(root, *args):
    return subprocess.run(['bash', str(SCRIPT), *args], capture_output=True, text=True,
                          env={**os.environ, 'INFRATAK_SCAN_ROOT': str(root)})


def _server(root):
    _put(root, '/etc/systemd/system/takwerx-console.service', '[Service]\nWorkingDirectory=/opt/infratak\n')
    _put(root, '/opt/infratak/app.py', 'import os\nVERSION = "10.5.1-alpha"\n')
    _put(root, '/opt/infratak/VERSION', 'not a module\n')
    _put(root, '/opt/infratak/helper.py', 'X = 1\n')
    _put(root, '/opt/infratak/some_module.py', "MODULE_VERSION = '1.11.1'\n")
    _put(root, '/opt/infratak/other_module.py', '__version__ = "2.0.0"\nMODULE_VERSION = __version__\n')
    _put(root, '/opt/own-service/app/VERSION', '0.1.5\n')
    _put(root, '/opt/infratak-mod-demo/src/VERSION', '1.0.0\n')


def test_lists_every_kind_of_module(tmp_path):
    _server(tmp_path)
    r = _run(tmp_path)
    assert r.returncode == 0, r.stderr
    rows = {line.split()[0]: line.split()[1:] for line in r.stdout.splitlines()[1:]}
    assert rows == {
        'infra-TAK': ['10.5.1-alpha', '/opt/infratak'],
        'demo': ['1.0.0', '/opt/infratak-mod-demo/src'],
        'own-service': ['0.1.5', '/opt/own-service/app'],
        'some_module': ['1.11.1', '/opt/infratak/some_module.py'],
        'other_module': ['2.0.0', '/opt/infratak/other_module.py'],
    }


def test_markdown_rows(tmp_path):
    _server(tmp_path)
    out = _run(tmp_path, '--markdown').stdout.splitlines()
    assert out[:2] == ['| Module | Version | Where |', '|---|---|---|']
    assert '| demo | 1.0.0 | `/opt/infratak-mod-demo/src` |' in out


def test_text_that_is_not_a_version_is_not_printed(tmp_path):
    _server(tmp_path)
    _put(tmp_path, '/opt/odd/VERSION', 'a | b $(id) `x`\n')
    r = _run(tmp_path, '--markdown')
    assert '| odd | unknown | `/opt/odd` |' in r.stdout
    assert '$(id)' not in r.stdout


def test_server_without_a_console(tmp_path):
    _put(tmp_path, '/opt/own-service/app/VERSION', '0.1.5\n')
    r = _run(tmp_path)
    assert r.returncode == 0
    assert 'own-service' in r.stdout
    assert 'Console folder not found' in r.stderr


def test_wrong_option(tmp_path):
    assert _run(tmp_path, '--fix').returncode == 2
