---
name: read-config-safely
description: Read env and JSON config files without seeing secrets. Use whenever you need to read, open, grep, or show the contents of .env, .env-dev, dev.env, config.json, settings.json, or any other *.env or *.json file that may hold passwords, tokens, or keys.
---

# Read config files safely

Config files can hold passwords, API keys, tokens, and private keys. Never read them directly. Read them through the sanitizer script. It prints the file with every secret value replaced by `<REDACTED>`. Names, hosts, ports, project IDs, and other plain values stay visible.

## Steps

1. Run the script. It works from any folder:

   ```
   python "$HOME/.claude/skills/read-config-safely/scripts/sanitize-secrets.py" <path to the env or json file>
   ```

2. Work from the printed output only.

## Rules

- Do not open these files with the Read tool, `cat`, `type`, `Get-Content`, `grep`, `rg`, or any other way. Always use the script.
- If the script fails (it prints `error:` and exits with a non-zero code), stop. Do not read the raw file as a fallback. Tell the user what the error says.
- `<REDACTED>` means the real value is hidden on purpose. Do not try to guess, rebuild, or find it elsewhere. If you need a secret value to finish the task, ask the user.
- Never copy secrets into docs, plans, or any other file.
- The script prints to the screen. It never changes the original file.

## What the script hides

- Values whose key name looks secret: password, secret, token, key, cookie, credential, and similar. This includes names that run words together, such as `DBPASS`. Route paths (`/users`), web URLs without an IP address, and HTTP methods (`GET`) stay visible, because they are not secret. Secrets inside them, such as `?token=...`, are still hidden.
- Values that look like secrets: private key blocks, login tokens (JWTs), cloud and Git tokens, Slack and Discord webhook links, long random strings.
- Login header values that start with `Basic`, `Bearer`, `Digest`, or `Negotiate`, such as `Basic eXAmpLEwYXNz`.
- The `Value` field next to a header name that looks secret, such as `{"Path": "Authorization", "Value": "..."}`. The header fields can be named `Path`, `Name`, or `Header`.
- The password part of connection strings such as `redis://:pass@host` or `user:pass@tcp(host)/db`.
- Secret parts inside longer values, such as `Password=...;` or `?token=...`.
- Secrets inside JSON text stored in a value.
- Any env line it cannot parse. It hides the whole line to stay safe.

## What the script removes

- Any field whose value is a URL with a raw IP address, such as `http://10.0.0.5:8080`. In JSON, an object that holds such a field is removed whole.
- The top-level `Redis` and `Database` blocks (or env lines with those names), in any letter case.

A missing field in the output can mean the script removed it on purpose.

## Enforcement

A check in `~/.claude/settings.json` runs `~/.claude/hooks/block_raw_config_read.py` before every Read, Grep, Bash, and PowerShell call, in every project. It blocks any call that names a `.env` or `.json` file, except a call that runs the sanitizer script on it. When you see "Blocked", run the sanitizer script instead.
