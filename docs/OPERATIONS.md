# Running a production server

What to do on a normal week, before an update, and when something breaks. Details live in the
pages this one links to. Back to the [README](../README.md).

## Fill this in, and keep it somewhere private

Not in this repository: it is public. Print a copy too, because the server may be what is down.

| | |
|---|---|
| Server name and address | |
| Hosting provider, account owner, support link | |
| Domain registrar and DNS login owner | |
| Who can sign in over SSH (at least two people) | |
| Where the console password is kept | |
| Where off-server backups are kept | |
| First person to call | |
| Second person, if no answer in 15 minutes | |
| Who tells the users, and how (not through TAK) | |

## Every week (5 minutes)

1. Open **Guard Dog**. Every monitor is green, and the **Activity log** shows no restarts you
   can't explain.
2. In **Guard Dog → Full-stack backups** press **Back up now**. Wait for **complete**.
3. Download it and store it off the server. The server keeps only the last 3, and they are lost
   with the server.

## Update

Do it on the [staging server](#a-staging-server) first, then on production at a quiet hour.

1. Read the release notes for the version you are going to.
2. Take a snapshot of the whole server at your hosting provider.
3. Take a full-stack backup, and download it.
4. Press **Update Now** in the console. Update one module at a time after that, and check each
   one before the next: sign in to the console, connect one phone to TAK Server, open the
   CloudTAK map, play one video stream.
5. Open **Guard Dog** and press **↻ Update Guard Dog**.
6. List your add-on modules again: `sudo bash scripts/module-versions.sh`. A console update can
   break a module that was installed by hand. Open the page of each one.

If the console doesn't come back: [Universal recovery](RECOVERY.md#universal-recovery-ssh).
If Authentik doesn't: [Go back after a failed Authentik move](RECOVERY.md#go-back-after-a-failed-authentik-move).

## Backup and restore

| What went wrong | Use |
|---|---|
| One module's settings or data are bad | **Guard Dog → Full-stack backups → Restore**, on the same server |
| An update broke the server | The snapshot from step 2 of the update |
| The server is gone | The provider's snapshot, on a new server. Then point DNS at it. |

- A full-stack backup covers TAK Server (settings, certificates, database), Authentik, TAK Portal,
  CloudTAK, Node-RED, MediaMTX settings and the console's own settings. **It does not cover
  video recordings, uploads, or modules you installed by hand.** Back those up yourself.
- Restore is made for the **same server**. Moving a full-stack backup to a new one is not a
  supported path, so keep snapshots as well.
- The backup holds certificates, keys and password hashes. Store it encrypted.
- Try a restore on staging twice a year. A backup nobody has restored is a guess.

## Certificates

| Certificate | Who renews it | What you do |
|---|---|---|
| Websites (Caddy, Let's Encrypt) | Caddy, about 30 days before expiry | Nothing. Your outside monitor should warn if one gets under 14 days. |
| TAK Server on 8446 (Let's Encrypt) | infra-TAK, from 35 days before expiry | Act on a Guard Dog email. It comes at 25 days, which means renewal isn't working. |
| TAK Server's own CA (Intermediate) | You | Guard Dog warns from 90 days. Follow [Certificate rotation](GUARDDOG.md#certificate-rotation-workflow). Users must enroll again **before** you press **Revoke Old CA**. |
| TAK Server's own CA (Root) | You, about every 10 years | Every user must enroll again. Plan a day for it. |

## Monitoring

Guard Dog runs **on** the server. It restarts what fails and sends email, but it can't send
anything when the server, its network or its email is down. So have something outside look in.

1. **Inside:** deploy **Email Relay** and **Guard Dog**. In **Guard Dog → Notifications** set the
   email and a nickname (such as `Production`), then press **Send test email**.
2. **Outside:** use any uptime service, or [Uptime Kuma](https://github.com/louislam/uptime-kuma)
   on a different server at a different provider. Add these checks, every 5 minutes or less, with an
   alert after 2 failures:

| Check | Type | Address | Good answer |
|---|---|---|---|
| TAK Server | HTTPS | `https://infratak.<domain>/health` | 200 |
| TAK Server, as phones see it | TCP | `takserver.<domain>` port 8089 | Connects |
| Authentik | HTTPS | `https://tak.<domain>/-/health/live/` | 200 |
| CloudTAK | HTTPS | `https://map.<domain>/` | 200 |
| MediaMTX | TCP | `stream.<domain>` port 8554 | Connects |

   These are the default names. Use yours if you changed them, and leave out what you don't run.
   Turn on the certificate-expiry warning for the HTTPS checks.
3. **Prove it.** On staging, stop one service and wait for the alert to arrive on your phone.

## When something is down

1. Look at the outside monitor: one service, or all of them?
2. **All of them:** the hosting provider's status page, then its console. Is the server running, and
   is the disk full (`df -h`)?
3. **One of them:** open its page in the console and read the log. Guard Dog tries a restart by
   itself, so give it 5 minutes before you do.
4. **Can't reach the console:** [Recovery](RECOVERY.md#recovery--backdoor-when-authentik-or-caddy-is-broken).
5. Tell the users what is down and when you will write again.
6. No progress in 15 minutes: call the next person on your list.
7. Afterwards write down what happened, and what would have caught it earlier.

## A staging server

A second, smaller server where updates and modules go first.

- **Size:** the [requirements](INSTALL.md#requirements), so 4 cores, 8 GB of memory and 50 GB of
  disk. Same operating system version as production.
- **A separate domain** with a wildcard DNS record: `example.net` when production is `example.org`,
  not `staging.example.org`. Browsers send production's sign-in cookies to every name below its
  domain.
- **Its own certificates and users.** Install it fresh with [INSTALL.md](INSTALL.md) and make a few
  test users. Don't copy production's database or CA: a leak from staging would then be a leak from
  production.
- **Never federate it** with production, and set the Guard Dog nickname to `Staging`.
- Take a snapshot when it is clean, and go back to it after each test.

Test an update or a module there with the checks in [Update](#update), step 4, plus a restart of the
server. Leave it running for a day before you do the same on production.

## Your module list

Keep one table per server with the private notes above, and refresh it after every change:

```bash
sudo bash scripts/module-versions.sh --markdown
```

It lists infra-TAK itself and the modules you added: custom modules, modules that run in their own
folder under `/opt`, and modules that put a file into the console folder. The versions of
infra-TAK's own modules (TAK Server, Authentik, CloudTAK, MediaMTX) are on their pages in the console.
