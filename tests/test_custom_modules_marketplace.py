# SPDX-License-Identifier: AGPL-3.0-or-later
# infra-TAK — TAK Infrastructure Platform
# Copyright (C) 2026 Andreas Johansson (TAKWERX)
"""Marketplace → "Add a custom module": a private GitHub repo + a token the operator made.

Covers the input rules (modules/custom_modules.py), the broker's fourth fixed systemd-run
shape (what the console sends is accepted, every one-token variant is refused), the root job
script's own checks, and the console routes end to end against a local git repository: the
token reaches git only through the environment and is never returned by the API.
"""
import importlib.util
import json
import os
import pathlib
import re
import subprocess
import sys
import types

import pytest

REPO = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
from modules import custom_modules as cm  # noqa: E402

APP = (REPO / 'app.py').read_text(encoding='utf-8')
BROKER_PY = REPO / 'broker' / 'takwerx_broker.py'
JOB_SH = REPO / 'broker' / 'custom-module-job.sh'
TOKEN = 'github_pat_' + 'A1b2C3d4E5f6G7h8I9j0' * 3   # made up  # gitleaks:allow


# ── input rules ───────────────────────────────────────────────────────────────

@pytest.mark.parametrize('url,owner,repo', [
    ('https://github.com/jpat-12/TAK-PluginSuite-CrowdCAD', 'jpat-12', 'TAK-PluginSuite-CrowdCAD'),
    ('https://github.com/jpat-12/TAK-PluginSuite-CrowdCAD.git', 'jpat-12', 'TAK-PluginSuite-CrowdCAD'),
    ('https://github.com/a/b.c/', 'a', 'b.c'),
])
def test_repo_url_accepted(url, owner, repo):
    o, r, canon = cm.parse_repo_url(url)
    assert (o, r) == (owner, repo)
    assert canon == f'https://github.com/{owner}/{repo}.git'


@pytest.mark.parametrize('url', [
    'http://github.com/a/b', 'https://gitlab.com/a/b', 'https://github.com/a',
    'https://github.com/a/b/tree/main', 'https://x:y@github.com/a/b', 'https://github.com/a/..',
    'git@github.com:a/b.git', 'https://github.com/a/b?x=1', 'https://github.com.evil.io/a/b',
    'https://github.com/-a/b', '', None, 'https://github.com/a/b c',
])
def test_repo_url_refused(url):
    with pytest.raises(cm.CustomModuleError):
        cm.parse_repo_url(url)


def test_slug_and_ref_and_token():
    assert cm.slug_for('TAK-PluginSuite-CrowdCAD') == 'tak-pluginsuite-crowdcad'
    assert cm.slug_for('My_Module.v2') == 'my-module-v2'
    assert cm.check_ref('') == ''
    assert cm.check_ref('dev') == 'dev' and cm.check_ref('release/v1.2') == 'release/v1.2'
    for bad in ('-x', '--upload-pack=x', 'a..b', 'a b', 'x.lock', 'a//b'):
        with pytest.raises(cm.CustomModuleError):
            cm.check_ref(bad)
    assert cm.check_token(' ' + TOKEN + ' ') == TOKEN
    for bad in ('', 'short', 'ghp_with space and more letters', 'x' * 300):
        with pytest.raises(cm.CustomModuleError):
            cm.check_token(bad)


def test_manifest_defaults_and_rules():
    m = cm.check_manifest(None, 'demo', 'Demo')
    assert m == {'name': 'Demo', 'description': '', 'install': 'install.sh', 'install_args': [],
                 'uninstall': None, 'checkout_dir': '/opt/infratak-mod-demo/src'}
    m = cm.check_manifest({'name': 'CrowdCAD', 'install_args': ['--tak-group', 'ALL'],
                           'uninstall': 'infratak/uninstall.sh',
                           'checkout_dir': '/opt/crowdcad-tak/src'}, 'x', 'x')
    assert m['checkout_dir'] == '/opt/crowdcad-tak/src' and m['install_args'] == ['--tak-group', 'ALL']
    for bad in ({'install': '../x.sh'}, {'install': '/bin/sh'}, {'install': None},
                {'uninstall': 'a/../../x'}, {'install_args': ['$(id)']}, {'install_args': ['a b']},
                {'install_args': 'x'}, {'checkout_dir': '/opt/tak/src'},
                {'checkout_dir': '/opt/infratak/src'}, {'checkout_dir': '/etc/x/src'},
                {'checkout_dir': '/opt/x'}, {'checkout_dir': '/opt/../etc/src'},
                {'checkout_dir': '/opt/infratak-broker/src'}, {'name': ''}, {'name': 'x' * 81}, []):
        with pytest.raises(cm.CustomModuleError):
            cm.check_manifest(bad, 'x', 'x')


def test_token_never_on_argv_and_redacted():
    argv = cm.clone_argv('/usr/bin/git', 'https://github.com/a/b.git', '/s/src.new', 'dev')
    assert argv[-3:] == ['--', 'https://github.com/a/b.git', '/s/src.new']
    assert TOKEN not in ' '.join(argv)
    env = cm.git_env(TOKEN)
    assert env['GIT_TERMINAL_PROMPT'] == '0' and env['GIT_CONFIG_NOSYSTEM'] == '1'
    assert env['GIT_CONFIG_KEY_0'] == 'http.https://github.com/.extraheader'
    assert TOKEN not in env['GIT_CONFIG_VALUE_0']          # only base64 of it, in a header
    assert 'GIT_CONFIG_COUNT' not in cm.git_env('')
    text = (f'fatal: {TOKEN} ghp_{"x" * 36} Authorization: {cm.auth_header(TOKEN)} '  # gitleaks:allow
            f'{cm.auth_header(TOKEN)[6:]}')
    out = cm.redact(text, [TOKEN])
    assert TOKEN not in out and 'ghp_' not in out and cm.auth_header(TOKEN)[6:] not in out


def test_github_check_messages():
    import urllib.error

    def opener(code):
        def _o(req, timeout=None):
            assert req.get_header('Authorization') == 'Bearer ' + TOKEN
            raise urllib.error.HTTPError(req.full_url, code, 'x', {}, None)
        return _o
    with pytest.raises(cm.CustomModuleError, match='refused the token'):
        cm.github_repo_info('a', 'b', TOKEN, opener=opener(401))
    with pytest.raises(cm.CustomModuleError, match='cannot read a/b'):
        cm.github_repo_info('a', 'b', TOKEN, opener=opener(404))

    class R:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return json.dumps({'full_name': 'a/b', 'private': True, 'default_branch': 'main'}).encode()
    assert cm.github_repo_info('a', 'b', TOKEN, opener=lambda req, timeout=None: R()) == {
        'private': True, 'default_branch': 'main', 'full_name': 'a/b'}


def test_private_json_is_0600(tmp_path):
    p = tmp_path / 'c' / 'tokens.json'
    cm.save_json_private(str(p), {'x': TOKEN})
    assert oct(p.stat().st_mode & 0o777) == '0o600'
    assert cm.load_json(str(p), {}) == {'x': TOKEN}
    assert cm.load_json(str(tmp_path / 'none'), {}) == {}


def test_log_parsing():
    log = 'old\n==> EXIT 0\n==> [console] custom module job abc: install x\n==> Running\n'
    part = cm.log_since_marker(log, '==> [console] custom module job abc')
    assert part.startswith('==> [console]') and cm.job_result(part) == (False, False)
    assert cm.job_result(part + '==> EXIT 3\n') == (True, False)
    assert cm.job_result(part + '==> EXIT 0\n') == (True, True)
    assert cm.log_since_marker(log, 'nope') == ''


# ── broker: the fourth fixed systemd-run shape ────────────────────────────────

@pytest.fixture(scope='module')
def broker():
    spec = importlib.util.spec_from_file_location('takwerx_broker_cm_test', BROKER_PY)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


SCRIPT = str(REPO / 'broker' / 'custom-module-job.sh')
JOB_DIR = '/opt/infratak/.config/custom-modules/crowdcad'
SHAPE = cm.unit_argv(SCRIPT, 'install', 'crowdcad', JOB_DIR)


def test_broker_accepts_the_console_shape(broker):
    broker._check_systemd_run(SHAPE)
    broker._check_systemd_run(cm.unit_argv(SCRIPT, 'remove', 'crowdcad', JOB_DIR, selinux=True))
    assert broker._CUSTOM_ALLOWED_SETENV == set(cm.JOB_SETENV)
    assert broker._CUSTOM_LOG == cm.LOG_FILE and broker._CUSTOM_UNIT_NAME == cm.UNIT_NAME
    assert broker._CUSTOM_SCRIPT_NAME == cm.JOB_SCRIPT_NAME
    assert cm.ROOT_JOB_SCRIPT == broker.ROOT_CODE_DIR + '/current/broker/' + cm.JOB_SCRIPT_NAME


def _variants():
    n = SHAPE.index('/bin/bash')
    yield 'other script', SHAPE[:n + 1] + ['/home/takwerx/custom-module-job.sh'] + SHAPE[n + 2:]
    yield 'dotdot script', SHAPE[:n + 1] + [str(REPO / 'broker' / '..' / 'broker' / 'custom-module-job.sh')] + SHAPE[n + 2:]
    yield 'other action', [('run' if a == 'install' else a) for a in SHAPE]
    yield 'bad slug', [('../x' if a == 'crowdcad' else a) for a in SHAPE]
    yield 'slug upper', [('CrowdCAD' if a == 'crowdcad' else a) for a in SHAPE]
    yield 'job dir other slug', SHAPE[:-1] + ['/opt/infratak/.config/custom-modules/other']
    yield 'job dir traversal', SHAPE[:-1] + ['/opt/infratak/../../etc/custom-modules/crowdcad']
    yield 'job dir relative', SHAPE[:-1] + ['custom-modules/crowdcad']
    yield 'extra positional', SHAPE + ['--x']
    yield 'missing job dir', SHAPE[:-1]
    yield 'sh', [('/bin/sh' if a == '/bin/bash' else a) for a in SHAPE]
    yield 'BASH_ENV', SHAPE[:3] + ['--setenv=BASH_ENV=/tmp/x'] + SHAPE[3:]
    yield 'PATH hijack', [a.replace('--setenv=PATH=/usr/sbin:/usr/bin:/sbin:/bin', '--setenv=PATH=/tmp:/usr/bin') for a in SHAPE]
    yield 'HOME other', [a.replace('HOME=/root', 'HOME=/tmp') for a in SHAPE]
    yield 'other log', [a.replace(cm.LOG_FILE, '/var/log/x.log') for a in SHAPE]
    yield 'User property', SHAPE[:3] + ['--property=User=root'] + SHAPE[3:]
    yield 'ExecStartPre', SHAPE[:3] + ['--property=ExecStartPre=/bin/sh -c id'] + SHAPE[3:]
    yield 'unknown flag', SHAPE[:1] + ['--pty'] + SHAPE[1:]
    yield 'custom unit, osup script', SHAPE[:n + 1] + ['/var/lib/infratak-os-upgrade.sh']
    yield 'osup unit, custom shape', [('--unit=infratak-os-upgrade' if a.startswith('--unit=') else a) for a in SHAPE]
    # the custom-module env is for THIS unit only
    yield 'kpatch with HOME', ['systemd-run', '--unit=infratak-kernel-patch', '--setenv=HOME=/root',
                               '/bin/bash', '/var/lib/infratak-kernel-patch.sh']


@pytest.mark.parametrize('label,argv', list(_variants()), ids=[v[0] for v in _variants()])
def test_broker_refuses_every_variant(broker, label, argv):
    with pytest.raises(broker.Denied):
        broker._check_systemd_run(argv)


def test_job_dir_rule_matches_the_broker():
    assert cm.job_dir_ok(JOB_DIR, 'crowdcad')
    assert not cm.job_dir_ok('/opt/x/custom-modules/other', 'crowdcad')
    assert not cm.job_dir_ok('/opt/../custom-modules/crowdcad', 'crowdcad')
    assert not cm.job_dir_ok('/opt/x y/custom-modules/crowdcad', 'crowdcad')


# ── the root job script's own checks (no root needed: it refuses first) ───────

def _job(*args):
    r = subprocess.run(['bash', str(JOB_SH)] + list(args), capture_output=True, text=True, timeout=30)
    return r.returncode, r.stdout


def test_job_script_is_valid_bash_and_ends_with_exit():
    assert subprocess.run(['bash', '-n', str(JOB_SH)]).returncode == 0
    rc, out = _job('install', 'x', '/tmp/custom-modules/x')
    assert rc == 1 and out.rstrip().endswith('==> EXIT 1')


@pytest.mark.skipif(os.geteuid() != 0, reason='input checks run after the root check')
@pytest.mark.parametrize('args', [('run', 'x', '/a/custom-modules/x'), ('install', '../x', '/a/custom-modules/x'),
                                  ('install', 'x', '/a/custom-modules/y'), ('install', 'x', '/a/../custom-modules/x'),
                                  ('install', 'x', '//a/custom-modules/x')])
def test_job_script_refuses_bad_input(args):
    rc, out = _job(*args)
    assert rc == 1 and '==> ERROR' in out


def test_job_script_rechecks_job_json_like_the_console():
    """The python block in the job script holds the same reserved names as the module."""
    src = JOB_SH.read_text()
    for name in cm._RESERVED_OPT:
        assert f"'{name}'" in src, name
    assert r'[A-Za-z0-9@%+=:,./_-]{1,200}' in src and cm._ARG_RE.pattern == r'^[A-Za-z0-9@%+=:,./_-]{1,200}$'


# ── console routes, end to end against a local repository ────────────────────

def _block():
    start = APP.index('# ── Marketplace → "Add a custom module"')
    end = APP.index("@app.route('/customization')")
    return APP[start:end]


@pytest.fixture
def console(tmp_path, monkeypatch):
    flask = pytest.importorskip('flask')
    import secrets
    import shutil
    import threading
    import time
    from datetime import datetime

    src = tmp_path / 'upstream'
    src.mkdir()
    git = ['git', '-C', str(src), '-c', 'user.email=t@t', '-c', 'user.name=t']
    subprocess.run(['git', 'init', '-q', '-b', 'main', str(src)], check=True)
    (src / 'install.sh').write_text('#!/bin/bash\necho hi\n')
    (src / 'infratak-module.json').write_text(json.dumps({'name': 'Demo <b>x</b>', 'install_args': ['--a']}))
    subprocess.run(git + ['add', '-A'], check=True)
    subprocess.run(git + ['commit', '-qm', 'init'], check=True)

    seen = {'clone_env': None, 'launch': [], 'log': tmp_path / 'job.log', 'unit': 'inactive'}
    seen['log'].write_text('')

    def fake_clone_argv(g, url, dest, ref=''):
        assert url == 'https://github.com/jpat-12/demo.git'
        return [g, 'clone', '-q', str(src), dest]
    monkeypatch.setattr(cm, 'clone_argv', fake_clone_argv)
    monkeypatch.setattr(cm, 'github_repo_info', lambda o, r, t: {'private': True, 'default_branch': 'main',
                                                                  'full_name': f'{o}/{r}'})
    real_run = subprocess.run

    def fake_run(argv, **kw):
        if argv[0] == 'systemctl':
            return types.SimpleNamespace(returncode=0, stdout=seen['unit'] + '\n', stderr='')
        if argv[0] == 'systemd-run':
            seen['launch'].append(argv)
            with open(seen['log'], 'a') as f:
                f.write('==> Running install.sh\n==> EXIT 0\n')
            return types.SimpleNamespace(returncode=0, stdout='', stderr='')
        if argv[0] == 'getenforce':
            return types.SimpleNamespace(returncode=1, stdout='', stderr='')
        if len(argv) > 1 and argv[1] == 'clone':
            seen['clone_env'] = kw.get('env')
        return real_run(argv, **kw)
    fake_sub = types.SimpleNamespace(run=fake_run)

    app = flask.Flask('t')
    ns = {'app': app, 'login_required': lambda f: f, 'request': flask.request, 'jsonify': flask.jsonify,
          'send_from_directory': flask.send_from_directory,
          'CONFIG_DIR': str(tmp_path / 'cfg'), 'BASE_DIR': str(REPO), '_cm': cm, 'os': os, 'json': json,
          'shutil': shutil, 'threading': threading, 'time': time, 'secrets': secrets,
          'datetime': datetime, 'subprocess': fake_sub, '_sudo_wrap': lambda a: a,
          '_write_priv': lambda p, c, mode='w', perm=None: open(seen['log'], mode).write(c),
          '_read_priv': lambda p: seen['log'].read_text(), 'audit': lambda *a, **k: None,
          '_require_admin_password': lambda data=None: None if (data or flask.request.get_json() or {}).get(
              'password') == 'pw' else (flask.jsonify({'success': False, 'error': 'Invalid admin password'}), 403)}
    exec(compile(_block(), 'app.py:custom-modules', 'exec'), ns)
    ns['_seen'] = seen
    ns['_client'] = app.test_client()
    return ns


def _wait(ns):
    import time
    for _ in range(200):
        if not ns['_CM_DOWNLOAD'].get('running'):
            return
        time.sleep(0.05)
    raise AssertionError('download did not finish')


def test_console_add_update_remove(console, broker):
    c = console['_client']
    body = {'repo_url': 'https://github.com/jpat-12/demo', 'token': TOKEN, 'password': 'pw'}
    assert c.post('/api/marketplace/custom-modules', json=dict(body, password='no')).status_code == 403
    r = c.post('/api/marketplace/custom-modules', json=body)
    assert r.status_code == 200, r.get_json()
    _wait(console)
    assert console['_CM_DOWNLOAD']['error'] == '', console['_CM_DOWNLOAD']
    env = console['_seen']['clone_env']
    assert env['GIT_CONFIG_KEY_0'] == 'http.https://github.com/.extraheader'
    # the job started in the shape the broker allows
    (argv,) = console['_seen']['launch']
    assert argv[-3:] == ['install', 'demo', os.path.join(console['CONFIG_DIR'], 'custom-modules', 'demo')]
    broker_argv = list(argv)
    broker_argv[-1] = '/opt/infratak/.config/custom-modules/demo'
    broker._check_systemd_run(broker_argv)
    job = json.loads(pathlib.Path(console['CONFIG_DIR'], 'custom-modules', 'demo', 'job.json').read_text())
    assert job['install_args'] == ['--a'] and job['checkout_dir'] == '/opt/infratak-mod-demo/src'
    # the token is saved 0600 and nowhere else; the list never returns it
    tok_file = pathlib.Path(console['CONFIG_DIR'], cm.TOKENS_NAME)
    assert oct(tok_file.stat().st_mode & 0o777) == '0o600'
    for f in pathlib.Path(console['CONFIG_DIR']).rglob('*'):
        if f.is_file() and f != tok_file:
            assert TOKEN not in f.read_text(errors='replace'), f
    listing = c.get('/api/marketplace/custom-modules')
    assert TOKEN not in listing.get_data(as_text=True)
    d = listing.get_json()
    (m,) = d['modules']
    assert m['installed'] and m['token_saved'] and m['name'] == 'Demo <b>x</b>' and len(m['commit']) == 40
    assert d['job']['ok'] and d['job']['finished']
    # a second module with the same name from another repo is refused
    r = c.post('/api/marketplace/custom-modules', json=dict(body, repo_url='https://github.com/other/demo'))
    assert r.status_code == 409
    # update uses the saved token
    r = c.post('/api/marketplace/custom-modules/demo/update', json={'password': 'pw'})
    assert r.status_code == 200
    _wait(console)
    assert len(console['_seen']['launch']) == 2
    c.get('/api/marketplace/custom-modules')
    # forget the token, then update asks for one
    assert c.post('/api/marketplace/custom-modules/demo/forget-token').status_code == 200
    assert not c.get('/api/marketplace/custom-modules').get_json()['modules'][0]['token_saved']
    r = c.post('/api/marketplace/custom-modules/demo/update', json={'password': 'pw'})
    assert r.status_code == 400 and 'token' in r.get_json()['error']
    # remove runs the root job, and the record goes once it reports EXIT 0
    r = c.post('/api/marketplace/custom-modules/demo/remove', json={'password': 'pw'})
    assert r.status_code == 200
    assert console['_seen']['launch'][-1][-3] == 'remove'
    assert c.get('/api/marketplace/custom-modules').get_json()['modules'] == []
    assert not pathlib.Path(console['CONFIG_DIR'], 'custom-modules', 'demo').exists()


def test_console_refuses_a_busy_box_and_bad_input(console):
    c = console['_client']
    console['_seen']['unit'] = 'active'
    body = {'repo_url': 'https://github.com/jpat-12/demo', 'token': TOKEN, 'password': 'pw'}
    assert c.post('/api/marketplace/custom-modules', json=body).status_code == 409
    console['_seen']['unit'] = 'inactive'
    r = c.post('/api/marketplace/custom-modules', json=dict(body, repo_url=f'https://{TOKEN}@github.com/a/b'))
    assert r.status_code == 400 and TOKEN not in r.get_data(as_text=True)
    assert c.post('/api/marketplace/custom-modules', json=dict(body, token='nope')).status_code == 400


def test_page_renders_module_names_as_text_only():
    html = (REPO / 'templates' / 'marketplace.html').read_text()
    js = html[html.index('id="cm-job"'):]
    assert 'innerHTML' not in js and 'insertAdjacentHTML' not in js
    assert 'type="password" id="cm-token"' in html


def test_every_write_route_is_password_gated():
    block = _block()
    for route in re.findall(r"@app\.route\('([^']+)', methods=\['POST'\]\)\n@login_required\ndef (\w+)", block):
        body = block[block.index('def ' + route[1]):]
        body = body[:body.index('\n\n\n') if '\n\n\n' in body else len(body)]
        if route[1] == 'custom_modules_forget_token_api':
            continue          # only takes access away
        assert '_require_admin_password(data)' in body, route


def test_agent_guide_downloads_and_matches_the_rules(console):
    r = console['_client'].get('/marketplace/custom-module-guide.md')
    assert r.status_code == 200 and 'attachment' in r.headers['Content-Disposition']
    guide = r.get_data(as_text=True)
    r.close()
    assert guide.startswith('# infra-TAK custom module')
    for name in cm._RESERVED_OPT:
        assert f'`{name}`' in guide, name
    for key in ('name', 'description', 'install', 'install_args', 'uninstall', 'checkout_dir'):
        assert f'`{key}`' in guide, key
    assert cm.slug_for('TAK-PluginSuite-CrowdCAD') in guide
    html = (REPO / 'templates' / 'marketplace.html').read_text()
    assert 'href="/marketplace/custom-module-guide.md"' in html
