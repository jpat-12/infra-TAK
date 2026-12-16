# infra-TAK custom module — packaging guide for coding agents

> Hand this file to your coding agent (Claude Code, Cursor, Copilot, …) when you build a module
> that will be installed through **infra-TAK → Marketplace → Custom modules**. It is the contract
> between your repository and the installer. Follow every **must**; the checklist at the end is
> what to verify before you tell the human the module is ready.

## 1. How infra-TAK installs your repository

The operator enters your **private GitHub repo URL**, an optional **branch or tag**, and a
**GitHub token** that can read the repo. infra-TAK then:

1. Checks the token can read the repo (GitHub API).
2. Makes a **shallow clone** (`--depth 1`) of that one branch, as the unprivileged console user.
   The token is used only for that download. **The clone contains no credentials.**
3. Reads `infratak-module.json` from the top of the repo (optional, see §3) and checks it.
4. Starts a root job (systemd unit `infratak-custom-module`) that:
   - copies the clone to the **checkout dir** (default `/opt/infratak-mod-<name>/src`, root-owned),
     keeping the previous one as `src.prev`;
   - runs your **install script** as root with `bash`, from inside the checkout dir.
5. Shows the job log live. The job ends with `==> EXIT <code>`; exit code 0 means installed.

**Update** repeats steps 2–5 with the latest commit of the same branch.
**Remove** runs your **uninstall script** (if you name one) and then deletes the checkout dir.

`<name>` is the repo name in lower case, with every run of other characters turned into `-`
(`TAK-PluginSuite-CrowdCAD` → `tak-pluginsuite-crowdcad`), at most 40 characters.

## 2. Repository layout

```
<repo>/
  install.sh               must: the entry point (or name another one in the manifest)
  uninstall.sh             should: undo what install.sh did (name it in the manifest)
  infratak-module.json     should: name, description, args, uninstall, checkout dir
  README.md                should: what the module does, its manual install, the version
  VERSION                  should: one line, the release (show it in the install log)
  …your code…
```

The install script **must** be in the repository (no `..`, no absolute path, no symlink that
leads outside the checkout — the job refuses those).

## 3. `infratak-module.json`

```json
{
  "name": "My Module for TAK",
  "description": "One line shown in the Marketplace list",
  "install": "install.sh",
  "install_args": ["--tak-group", "ALL"],
  "uninstall": "uninstall.sh",
  "checkout_dir": "/opt/my-module/src"
}
```

| Field | Default | Rule (the installer refuses anything else) |
|---|---|---|
| `name` | repo name | text, 1–80 characters |
| `description` | `""` | text, at most 300 characters |
| `install` | `install.sh` | relative path inside the repo: letters, digits, `._/-`, no `..` |
| `install_args` | `[]` | list of at most 30 plain words: letters, digits and `@%+=:,./_-` only. **No spaces, no `$`, no quotes.** Never a secret. |
| `uninstall` | none | same rule as `install` |
| `checkout_dir` | `/opt/infratak-mod-<name>/src` | exactly `/opt/<folder>/src`, `<folder>` in `[a-z0-9._-]`; never `tak`, `infratak`, `infra-tak`, `takwerx`, `tak-guarddog`, `containerd`, `mediamtx`, `meshrelay`, `google`, or `infratak-broker…` |

The file **must** be valid JSON (no comments, no trailing commas). Keep it at the top of the repo.

## 4. Rules for `install.sh`

- **Must be idempotent.** It runs on every install *and* every Update. Re-running must upgrade in
  place and keep the operator's settings, data and certificates. Never regenerate a secret or a
  certificate that already exists.
- **Must exit non-zero on failure** and print why. Use `set -euo pipefail`. The last thing the
  operator sees is your output, so make errors plain sentences.
- **Runs as root, non-interactively.** No prompts, no `read`, no TTY, no `sudo` (you are root).
  Environment: `PATH=/usr/sbin:/usr/bin:/sbin:/bin`, `HOME=/root`, `GIT_TERMINAL_PROMPT=0`.
- **Runs outside the console process**, so it may restart the console
  (`systemctl restart takwerx-console`). Do that last, after everything else succeeded.
- **Locate yourself, don't assume a path:** `HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"`.
  The checkout dir may be the default or the one in the manifest.
- **No `git pull` that needs credentials.** The checkout has no token; a pull fails fast. If your
  script pulls when run by hand, make that failure a warning, not an error, or skip it when the
  checkout is shallow (`git rev-parse --is-shallow-repository`). Updates come from the
  Marketplace **Update** button.
- **Multiplatform:** Ubuntu 22.04/24.04, Rocky/RHEL 9, x86_64 and ARM64. Use `apt-get`/`dnf`
  by detection, `ufw`/`firewalld` by detection. Pin package and image versions.
- **Your own service, user and folders.** Install under `/opt/<your-folder>/` (not inside the
  checkout, which is replaced on update), run your service as its own system user with its own
  systemd unit, keep state in `/opt/<your-folder>/data` (mode 700/600).
- **Never edit infra-TAK's `app.py` or other tracked files.** infra-TAK's "Update Now" does a
  forced checkout that erases such edits. To add a page or card to the console, use an import
  hook (`<name>_infratak.pth` in the console venv's site-packages that wraps the `app` module
  after it loads) — see how CrowdCAD for TAK does it — and make the hook fail closed (print and
  swallow every error, so the console always starts).
- **Caddy:** add your site below infra-TAK's user-blocks marker in the Caddyfile, validate with
  `caddy validate` before `systemctl reload caddy`, and keep a backup to put back on failure.
- **Secrets:** generate them at install time into `0600` files you own. Never print them, never
  pass them on a command line (`ps` shows it), never put them in `install_args`.
- **Log in steps** with lines like `==> Installing the service` so the operator can follow along.

## 5. Rules for `uninstall.sh`

- Stop and disable your services, remove your units, Caddy blocks, firewall rules, console hook
  and `/opt/<your-folder>` (ask nothing: Remove already asked for the admin password).
- Must succeed when run twice, and when install only got halfway.
- Exit non-zero on failure: the checkout is then kept so the operator can retry.
- Do not delete the checkout dir yourself; infra-TAK does that after you exit 0.

## 6. Security

- The operator's token must never appear in your repo, your logs or your config. You never see
  it: infra-TAK keeps it.
- No secrets, certs, real hostnames or real mission data in the repository (use `*.example`).
- Treat everything the installer downloads as untrusted: pin versions, check checksums.
- Keep TLS verification on. Don't open ports you don't need; firewall the ones you do.

## 7. Verify before handing it over (agent checklist)

Run these from the repo root and report the output to the human:

```bash
# manifest is valid JSON with only the known keys
python3 -c 'import json;d=json.load(open("infratak-module.json"));assert set(d)<={"name","description","install","install_args","uninstall","checkout_dir"},d;print("manifest ok")'
# scripts exist, are bash, and parse
bash -n install.sh && bash -n uninstall.sh && echo "syntax ok"
shellcheck -S warning install.sh uninstall.sh      # if shellcheck is installed
# no secrets in the tree
git ls-files | xargs grep -nIE '(ghp_|github_pat_|BEGIN [A-Z ]*PRIVATE KEY|password *=)' || echo "no secrets found"
```

On a test infra-TAK server (never production first):

1. Marketplace → **Custom modules** → enter the repo URL, branch, a fine-grained token
   (*Contents: Read-only* on this repo only) and the admin password → **Download & install**.
   The log must end with `done ✓` / `==> EXIT 0`.
2. Press **Update** with no new commit: it must succeed again and change nothing the operator set.
3. Press **Remove**: your service, units, Caddy blocks and folders must be gone, and the console
   must still start.
4. Install once more after Remove: it must work from scratch.

On a non-root infra-TAK console whose broker does not yet include the custom-module job, the
download works and the install step is refused; run it by hand on the server:
`sudo bash <console dir>/broker/custom-module-job.sh install <name> <console dir>/.config/custom-modules/<name>`.

Only call the module ready when all four steps pass.
