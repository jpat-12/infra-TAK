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
"""Custom modules from a private GitHub repository (Marketplace → "Add a custom module").

The operator gives a GitHub repository URL and a token they made on GitHub. The console
checks the token can read the repo, clones it into its own state folder with the token in an
HTTP header (never in a URL, on a command line, in .git/config or in a log), and starts the
root job (broker/custom-module-job.sh) that copies the checkout to /opt/<name>/src and runs
the repo's install script. That is the same thing an operator does by hand for CrowdCAD for
TAK today (`git clone` the private repo into /opt/crowdcad-tak/src, then `sudo bash
install.sh`), done from the Marketplace instead of a shell.

A repo may carry `infratak-module.json` at its top to say how it installs; without it the
defaults below apply (install.sh at the top, checkout in /opt/infratak-mod-<slug>/src):

    {
      "name": "CrowdCAD for TAK",               shown on the card (default: the repo name)
      "description": "Dispatch board bridge",   shown on the card
      "install": "install.sh",                  script run as root, relative to the repo
      "install_args": ["--tak-group", "ALL"],   its arguments
      "uninstall": "infratak/uninstall.sh",     run by Remove before the checkout is deleted
      "checkout_dir": "/opt/crowdcad-tak/src"   where the checkout lives (/opt/<name>/src)
    }

Pure helpers only (no import from app.py, no Flask): app.py owns the routes and the job
launch; tests drive everything here directly.
"""

import base64
import json
import os
import re
import urllib.error
import urllib.request

MANIFEST_NAME = 'infratak-module.json'
REGISTRY_NAME = 'custom_modules.json'          # in CONFIG_DIR, 0600: what is installed
TOKENS_NAME = 'custom_module_tokens.json'      # in CONFIG_DIR, 0600: tokens, nothing else
STATE_DIR_NAME = 'custom-modules'              # in CONFIG_DIR: <slug>/src, <slug>/job.json

UNIT_NAME = 'infratak-custom-module'
JOB_SCRIPT_NAME = 'custom-module-job.sh'
LOG_FILE = '/var/log/infratak-custom-module.log'
ROOT_JOB_SCRIPT = '/usr/local/lib/infratak-broker/current/broker/' + JOB_SCRIPT_NAME
ACTIONS = ('install', 'remove')
# Pinned by the broker (_check_systemd_run, custom-module shape) KEY=VALUE for KEY=VALUE.
JOB_SETENV = ('PATH=/usr/sbin:/usr/bin:/sbin:/bin', 'GIT_TERMINAL_PROMPT=0', 'HOME=/root')
SELINUX_UNCONFINED = 'SELinuxContext=system_u:system_r:unconfined_service_t:s0'

_REPO_URL_RE = re.compile(
    r'^https://github\.com/([A-Za-z0-9](?:[A-Za-z0-9-]{0,38}))/([A-Za-z0-9._-]{1,100}?)(?:\.git)?/?$')
SLUG_RE = re.compile(r'^[a-z0-9][a-z0-9-]{0,39}$')
_REF_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._/-]{0,99}$')
_TOKEN_RE = re.compile(r'^[A-Za-z0-9_]{20,255}$')
_REL_SCRIPT_RE = re.compile(r'^[A-Za-z0-9._][A-Za-z0-9._/-]{0,199}$')
_CHECKOUT_RE = re.compile(r'^/opt/([a-z0-9][a-z0-9._-]{0,62})/src$')
_ARG_RE = re.compile(r'^[A-Za-z0-9@%+=:,./_-]{1,200}$')
# /opt/<name> names a checkout may never take: infra-TAK's own and TAK Server's.
_RESERVED_OPT = frozenset({'tak', 'infratak', 'infra-tak', 'takwerx', 'tak-guarddog',
                           'containerd', 'mediamtx', 'meshrelay', 'google'})
_TOKEN_SHAPES = re.compile(r'(gh[pousr]_[A-Za-z0-9_]{20,}|github_pat_[A-Za-z0-9_]{20,})')
MAX_LOG_TAIL = 64 * 1024


class CustomModuleError(ValueError):
    """A refusal the operator can act on; the message goes to the page as is."""


# ── Input checks ──────────────────────────────────────────────────────────────

def parse_repo_url(url):
    """(owner, repo, canonical https URL) for a github.com repository URL, or raise.
    Only https://github.com/<owner>/<repo>[.git]: no credentials in the URL, no other
    host, no path past the repo name."""
    url = (url or '').strip()
    if '@' in url:
        raise CustomModuleError('Put the token in the token box, not in the URL.')
    m = _REPO_URL_RE.match(url)
    if not m:
        raise CustomModuleError('Enter the repository as https://github.com/<owner>/<repo>.')
    owner, repo = m.group(1), m.group(2)
    if repo in ('.', '..') or repo.endswith('.git'):
        raise CustomModuleError('That is not a repository name.')
    return owner, repo, f'https://github.com/{owner}/{repo}.git'


def slug_for(repo):
    """The module's short name: the repo name, lower case, [a-z0-9-], at most 40 long."""
    s = re.sub(r'[^a-z0-9]+', '-', (repo or '').lower()).strip('-')[:40].strip('-')
    if not SLUG_RE.match(s):
        raise CustomModuleError('Could not make a module name from that repository name.')
    return s


def check_ref(ref):
    """'' (the default branch) or a branch/tag name git accepts and cannot read as an option."""
    ref = (ref or '').strip()
    if not ref:
        return ''
    if not _REF_RE.match(ref) or '..' in ref or ref.endswith(('/', '.lock', '.')) or '//' in ref:
        raise CustomModuleError('That branch or tag name is not valid.')
    return ref


def check_token(token):
    """A GitHub token: classic (ghp_…), fine-grained (github_pat_…) or another gh?_ kind."""
    token = (token or '').strip()
    if not _TOKEN_RE.match(token):
        raise CustomModuleError('That does not look like a GitHub token (ghp_… or github_pat_…).')
    return token


def check_manifest(raw, slug, repo):
    """Validate infratak-module.json (a dict, or None when the repo has none) and fill the
    defaults. Everything here ends up on a root command line, so each field is checked
    against a tight pattern instead of being quoted and hoped for."""
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise CustomModuleError(f'{MANIFEST_NAME} must be a JSON object.')
    name = raw.get('name', repo)
    desc = raw.get('description', '')
    if not isinstance(name, str) or not name.strip() or len(name) > 80:
        raise CustomModuleError(f'{MANIFEST_NAME}: "name" must be text, at most 80 characters.')
    if not isinstance(desc, str) or len(desc) > 300:
        raise CustomModuleError(f'{MANIFEST_NAME}: "description" must be text, at most 300 characters.')

    def _script(key, default):
        v = raw.get(key, default)
        if v is None:
            return None
        if not isinstance(v, str) or not _REL_SCRIPT_RE.match(v) or '..' in v.split('/') \
                or v.startswith('/'):
            raise CustomModuleError(f'{MANIFEST_NAME}: "{key}" must be a path inside the repository.')
        return v

    install = _script('install', 'install.sh')
    if install is None:
        raise CustomModuleError(f'{MANIFEST_NAME}: "install" is required.')
    uninstall = _script('uninstall', None)
    args = raw.get('install_args', [])
    if not isinstance(args, list) or len(args) > 30 or \
            not all(isinstance(a, str) and _ARG_RE.match(a) for a in args):
        raise CustomModuleError(f'{MANIFEST_NAME}: "install_args" must be a list of plain words '
                                '(letters, digits and @%+=:,./_-).')
    checkout = raw.get('checkout_dir') or f'/opt/infratak-mod-{slug}/src'
    check_checkout_dir(checkout)
    return {'name': name.strip(), 'description': desc.strip(), 'install': install,
            'install_args': list(args), 'uninstall': uninstall, 'checkout_dir': checkout}


def check_checkout_dir(path):
    m = _CHECKOUT_RE.match(path or '') if isinstance(path, str) else None
    if not m or '..' in path or m.group(1) in _RESERVED_OPT or m.group(1).startswith('infratak-broker'):
        raise CustomModuleError(f'{MANIFEST_NAME}: "checkout_dir" must be /opt/<name>/src '
                                '(not one of infra-TAK\'s or TAK Server\'s folders).')
    return path


# ── Secrets ───────────────────────────────────────────────────────────────────

def auth_header(token):
    """The HTTP Authorization header git and the API both accept for any token kind."""
    return 'Basic ' + base64.b64encode(f'x-access-token:{token}'.encode()).decode()


def git_env(token, base_path='/usr/bin:/bin'):
    """Environment for a console-side git that talks to github.com with `token`.
    The token goes in through GIT_CONFIG_* (git >= 2.31): it is never on argv (ps), never
    written to .git/config, and git never prompts. No system or user git config is read."""
    env = {
        'PATH': base_path, 'LC_ALL': 'C', 'HOME': '/nonexistent',
        'GIT_TERMINAL_PROMPT': '0', 'GIT_ASKPASS': '/bin/false', 'SSH_ASKPASS': '/bin/false',
        'GIT_CONFIG_NOSYSTEM': '1', 'GIT_CONFIG_GLOBAL': os.devnull,
    }
    if token:
        env.update({'GIT_CONFIG_COUNT': '1',
                    'GIT_CONFIG_KEY_0': 'http.https://github.com/.extraheader',
                    'GIT_CONFIG_VALUE_0': 'Authorization: ' + auth_header(token)})
    return env


def redact(text, tokens=()):
    """Take every token (the ones given, and anything shaped like a GitHub token, and the
    Basic header that carries one) out of text bound for a page or a log."""
    text = str(text or '')
    for t in tokens:
        if t:
            text = text.replace(t, '***').replace(auth_header(t)[6:], '***')
    text = _TOKEN_SHAPES.sub('***', text)
    return re.sub(r'(?i)(authorization:\s*(?:basic|bearer|token)\s+)\S+', r'\1***', text)


def load_json(path, default):
    try:
        with open(path) as f:
            data = json.load(f)
        return data if isinstance(data, type(default)) else default
    except Exception:
        return default


def save_json_private(path, data):
    """Write JSON 0600, created 0600 before any byte goes in, replaced by rename."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f'{path}.tmp{os.getpid()}'
    try:
        os.unlink(tmp)
    except FileNotFoundError:
        pass
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'w') as f:
        json.dump(data, f, indent=1, sort_keys=True)
    os.replace(tmp, path)
    os.chmod(path, 0o600)


# ── GitHub ────────────────────────────────────────────────────────────────────

def github_repo_info(owner, repo, token, opener=None, timeout=20):
    """GET /repos/<owner>/<repo> with the token. Returns {'private', 'default_branch',
    'full_name'}; raises CustomModuleError with what to do when GitHub says no."""
    req = urllib.request.Request(
        f'https://api.github.com/repos/{owner}/{repo}',
        headers={'Authorization': 'Bearer ' + token, 'Accept': 'application/vnd.github+json',
                 'X-GitHub-Api-Version': '2022-11-28', 'User-Agent': 'infra-TAK-console'})
    try:
        with (opener or urllib.request.urlopen)(req, timeout=timeout) as r:
            data = json.loads(r.read().decode() or '{}')
    except urllib.error.HTTPError as e:
        if e.code == 401:
            raise CustomModuleError('GitHub refused the token (expired, revoked or mistyped).')
        if e.code in (403, 404):
            raise CustomModuleError(
                f'GitHub says the token cannot read {owner}/{repo}. Check the URL, and that the '
                'token has read access to this repository (fine-grained: Contents → Read; '
                'classic: the repo scope).')
        raise CustomModuleError(f'GitHub answered HTTP {e.code}.')
    except CustomModuleError:
        raise
    except Exception as e:
        raise CustomModuleError(f'Could not reach GitHub: {redact(e, [token])[:200]}')
    if not isinstance(data, dict) or not data.get('full_name'):
        raise CustomModuleError('GitHub sent an answer this console cannot read.')
    return {'private': bool(data.get('private')), 'default_branch': data.get('default_branch') or '',
            'full_name': data['full_name']}


def clone_argv(git, url, dest, ref=''):
    """Shallow clone of one branch or tag. `--` keeps the URL and path from being options."""
    argv = [git, '-c', 'core.hooksPath=' + os.devnull, 'clone', '--depth', '1',
            '--no-tags', '--single-branch']
    if ref:
        argv += ['--branch', ref]
    return argv + ['--', url, dest]


# ── The root job ──────────────────────────────────────────────────────────────

def job_spec(entry, manifest):
    """job.json: what the root job reads beside the checkout. The root script checks it again."""
    return {'slug': entry['slug'], 'repo_url': entry['repo_url'],
            'install': manifest['install'], 'install_args': manifest['install_args'],
            'uninstall': manifest['uninstall'], 'checkout_dir': manifest['checkout_dir']}


def unit_argv(script, action, slug, job_dir, selinux=False):
    """The one systemd-run shape the broker allows for a custom-module job."""
    if action not in ACTIONS or not SLUG_RE.match(slug or ''):
        raise CustomModuleError('bad job')
    argv = ['systemd-run', '--unit=' + UNIT_NAME,
            f'--description=infra-TAK custom module {action}: {slug} (detached)',
            '--property=StandardOutput=append:' + LOG_FILE,
            '--property=StandardError=append:' + LOG_FILE]
    if selinux:
        argv.append('--property=' + SELINUX_UNCONFINED)
    argv += ['--setenv=' + s for s in JOB_SETENV]
    return argv + ['--no-block', '/bin/bash', script, action, slug, job_dir]


def job_dir_ok(job_dir, slug):
    """What the broker accepts as the job folder: <console state>/custom-modules/<slug>."""
    return bool(isinstance(job_dir, str) and SLUG_RE.match(slug or '')
                and re.fullmatch(r'/[A-Za-z0-9._/-]+/' + STATE_DIR_NAME + '/' + re.escape(slug), job_dir)
                and '..' not in job_dir.split('/') and '//' not in job_dir)


def log_since_marker(text, marker):
    """The job log from the last line holding `marker` on (one job's output)."""
    text = text or ''
    i = text.rfind(marker)
    if i < 0:
        return ''
    out = text[text.rfind('\n', 0, i) + 1:]
    return out[-MAX_LOG_TAIL:]


def job_result(log_part):
    """(finished, ok) from a job's log: the root job always ends with `==> EXIT <code>`."""
    m = None
    for m in re.finditer(r'^==> EXIT (\d+)\s*$', log_part or '', re.M):
        pass
    if not m:
        return False, False
    return True, m.group(1) == '0'
