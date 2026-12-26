# Onigama FX • email enrollment

[Website signup button](https://t.me/Onigama_bot?start=sitebrief) · [Persian button](https://t.me/Onigama_bot?start=sitebrief_fa)

This extension runs on the same host as the existing OFX Telegram publisher. It collects verified opt-ins to news and occasional partner offers. It sends requested verification emails only. It never imports prospect lists, sends marketing campaigns, or infers brokerage registrations.

## Install on the existing OFX server

Run the bundled `ofx-brief.py` as root using `/usr/bin/python3 -I -B ofx-brief.py` in an interactive terminal. The source checkout alone contains no active configuration. Supported publishers are the unmodified Radar 3, Seven, Hub and Oro builds. The extension includes the Oro upgrade, including seven Tehran posting windows for the older hourly version. The current pause flag and SQLite delivery history survive. Unknown local edits stop the installer.

Enter your provider's SMTP hostname, TLS port (587 STARTTLS or 465 implicit TLS), verified From address, SMTP username, and send-only credential in the hidden prompt. Use a dedicated outbound account. Do not send credentials to Telegram, contribute them to Git, or pass them in shell arguments. The sender address is visible to email recipients. The login check happens before deployment. An accepted login does not guarantee inbox delivery. The host needs outbound SMTP and access to Telegram. No inbound port needs opening for the button.

The installer makes a root-only backup, starts a loopback service on 127.0.0.1:18764, restarts the existing Telegram publisher, and checks its private connection to the service. It restores the prior publisher on failed readiness. The newsletter process uses a separate systemd DynamicUser. The SMTP credential stays in /etc/ofx-brief/mail.json (root only), passed by systemd to the mail service. The Telegram bot receives only a local API credential. Re-run the installer with `--check` to check health or `--configure` to replace mail credentials. Protect server backups as they may contain addresses or credentials.

## Add to an existing website

Use the link in your CMS or paste [button.html](button.html). Use the Persian link and a Persian label for an RTL page. No page script is needed. The button opens the bot. Tap Start, then /subscribe, enter your own email address, and use /confirm followed by the eight-digit newsletter code sent to that address. The code only works in the initiating private chat, expires after 15 minutes, and allows five failed guesses. Telegram chat messages can remain in Telegram. Website and Telegram counts are based on the signup entry point and can include forwarded button links.

New scheduled channel photos include a newsletter button. Existing posts and the pinned board are unchanged. The owner can send /leads privately for current confirmed counts, pending requests and cumulative removals and delivery failures. /unsubscribe requests a code to remove an email. /privacy and /cancelbrief are also available. No email addresses are displayed in owner reports.

### Acceptance check

1. Run the installer and expect OFX BRIEF READY. If you see PHOTO_OFF, your existing publisher is paused. /on is only needed if you want to resume channel posts.
2. Open the website link, complete a signup with your own test mailbox, then check /leads from the owner account.
3. Repeat with the same address. It should count once. Use /unsubscribe, enter the removal code and check /leads again.
4. To export only confirmed emails as root, generate a fresh private CSV. Protect it, delete stale copies and refresh consent status before use. The bot never distributes CSV files.

```bash
umask 077
out=$(mktemp /root/ofx-confirmed-XXXXXXXX.csv) && /usr/bin/python3 -I -B /opt/ofx-brief/server.py export > "$out" && echo "$out"
```

Pending entries are removed after 15 minutes, and a removal deletes the address from the live list. Temporary keyed rate-limit entries expire after one hour. Retain the current consent text with any export. Apply your own sender and retention policies before sending any subsequent newsletter.

## Optional native web form

Skip this section for a simple website button. For an existing HTTPS Nginx server on the same machine, install the distribution's python3-waitress package, run the bundled installer with `--web` and provide the hostname only. Review [website.nginx](website.nginx), then include `/opt/ofx-brief/website.nginx` in the intended HTTPS server block only if /ofx/ is unused. Test the configuration with `nginx -t` before reloading. The installer does not edit your reverse proxy, DNS, firewall or website. Do not expose /internal/ or the local port. Ensure other proxies do not record confirmation URLs or request bodies. At https://YOUR-HOST/ofx/ the opt-in form works independently of Telegram. Web email links require a second, explicit confirmation. Inspect site privacy and sender disclosures before launch.

## Development

Run `python3 -m unittest -v` inside this directory for the local integration suite. No live mail or Telegram calls are made. `python3 build.py` regenerates the bundle from these sources and ../oro.sh. Never commit live databases, credentials or exports.
