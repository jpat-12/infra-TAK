# Custom modules from a private GitHub repository

Marketplace → **Custom modules** installs a module that lives in your own private GitHub
repository, the way CrowdCAD for TAK is installed by hand today (clone the private repo into
`/opt/<name>/src`, then `sudo bash install.sh`), from the console instead of a shell.

This is a different thing from a registry module (see [MODULE-DEVELOPMENT.md](MODULE-DEVELOPMENT.md)):
a custom module is not part of infra-TAK's code. infra-TAK only downloads it and runs its
installer as root. Whatever the installer sets up (a service, a console page through an import
hook like CrowdCAD's, Caddy routes) is the module's own business.

## For the operator

1. On GitHub make a token that can read the repository:
   - **Fine-grained** (recommended): Settings → Developer settings → Fine-grained tokens →
     *Only select repositories* → pick the repo → *Repository permissions* → **Contents: Read-only**.
     Give it an expiry you are happy to renew.
   - **Classic**: the `repo` scope (it can read every repository you can, so prefer fine-grained).
2. In the console open **Marketplace**, scroll to **Custom modules**, and enter the repository URL
   (`https://github.com/<owner>/<repo>`), a branch or tag if not the default branch, the token
   and the console admin password. Press **Download & install**.
3. The page shows the download, then the root install job's log live. When it ends with
   `done ✓` the module is installed.

**Update** downloads the latest commit of the same branch and runs the installer again (the
previous checkout is kept as `src.prev`). **Remove** runs the module's uninstall script if it
names one, then deletes the checkout. **Forget token** deletes the saved token.

Only add repositories you trust: their installer runs as root on this server.

### Where the token goes

- It is checked against `api.github.com` (HTTP header), then used by `git clone` as an HTTP
  header passed in the environment. It is never in a URL, on a command line, in `.git/config`
  or in a log, and the job log and every error are scrubbed of anything token-shaped.
- With *Remember the token* ticked it is saved in `.config/custom_module_tokens.json`
  (mode 600, the console's private config; full-stack backups include `.config`). Untick it
  and nothing is stored: **Update** then asks for a token.
- No API returns it. The page only shows whether one is saved.
- The root job never sees it: the console downloads, root only copies the download.

## For the module author

Put an `install.sh` at the top of the repository, or describe the install in
`infratak-module.json` at the top:

```json
{
  "name": "CrowdCAD for TAK",
  "description": "CrowdCAD dispatch board on the TAK map",
  "install": "install.sh",
  "install_args": ["--tak-group", "ALL"],
  "uninstall": "infratak/uninstall.sh",
  "checkout_dir": "/opt/crowdcad-tak/src"
}
```

| Field | Default | Rule |
|---|---|---|
| `name` | the repo name | text, at most 80 characters |
| `description` | empty | text, at most 300 characters |
| `install` | `install.sh` | a path inside the repo; run as root with `bash`, from the checkout |
| `install_args` | none | up to 30 plain words (letters, digits, `@%+=:,./_-`) |
| `uninstall` | none | a path inside the repo, run by **Remove** before the checkout is deleted |
| `checkout_dir` | `/opt/infratak-mod-<name>/src` | `/opt/<name>/src`, not one of infra-TAK's or TAK Server's folders |

What the installer can count on:

- It runs as root in the transient unit `infratak-custom-module`, outside the console, so it may
  restart the console (`takwerx-console`). Its output is the job log
  (`/var/log/infratak-custom-module.log`). `HOME=/root`, `GIT_TERMINAL_PROMPT=0`.
- The checkout is a shallow git clone of the chosen branch, owned by root, `origin` set to the
  plain `https://github.com/...` URL. It has **no credentials**: a `git pull` inside the installer
  fails fast instead of prompting. Updates come from the Marketplace **Update** button.
- An existing checkout at `checkout_dir` is replaced only if this job made it or it is a git
  checkout of the same repository (so a box where CrowdCAD was cloned by hand is adopted).
  Anything else there stops the job with nothing changed.
- Keep it idempotent: **Update** runs the same installer again.
