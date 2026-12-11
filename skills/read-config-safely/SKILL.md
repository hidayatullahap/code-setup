---
name: read-config-safely
description: Read and change env and JSON config files without seeing secrets. Use whenever you need to read, open, grep, show, add keys to, change, or copy values between .env, .env-dev, .env-stg, dev.env, stg.env, dev.json, stg.json, config-gke-uct.json, or any other *.env or *.json file that may hold passwords, tokens, or keys.
---

# Read config files safely

Config files can hold passwords, API keys, tokens, and private keys. Never read them directly. Read them through the sanitizer script. It prints the file with every secret value replaced by `<REDACTED>`. Names, hosts, ports, project IDs, and other plain values stay visible.

## Steps

1. Run the script. It works from any folder:

   ```
   python "$HOME/.claude/skills/read-config-safely/scripts/sanitize-secrets.py" <path to the env or json file>
   ```

   To read a config file from another git branch or commit, pipe `git show` into the script with `--stdin`:

   ```
   git show origin/main:dev.env | python "$HOME/.claude/skills/read-config-safely/scripts/sanitize-secrets.py" --stdin
   ```

   `cat <file>` piped the same way also works. The script tells JSON from env text by its first character: `{` or `[` means JSON.

2. Work from the printed output only. You may pipe it, such as `| grep Host`, or save it with `>` to a file that is not an env or JSON file.

## Rules

- Do not open these files with the Read tool, `cat`, `type`, `Get-Content`, `grep`, `rg`, or any other way. Always use the script.
- If the script fails (it prints `error:` and exits with a non-zero code), stop. Do not read the raw file as a fallback. Tell the user what the error says.
- `<REDACTED>` means the real value is hidden on purpose. Do not try to guess, rebuild, or find it elsewhere. If you need a secret value to finish the task, ask the user.
- You may copy the script's output into docs and plans, `<REDACTED>` markers included. Never write a real secret value into any file.
- Never save the output into an env or JSON file, such as `dev.json` or `stg.json`. The check blocks that.
- Write the script path out in full. A variable such as `python "$S" config.json` is blocked. This applies to both scripts.
- The script prints to the screen. It never changes the original file.

## Change config files

Never edit these files with the Edit or Write tool, `sed`, or your own script. Use the write script. It works from any folder.

Add or replace keys with values you give:

```
python "$HOME/.claude/skills/read-config-safely/scripts/set-config-keys.py" set dev.env NEW_KEY= OTHER_KEY=value
python "$HOME/.claude/skills/read-config-safely/scripts/set-config-keys.py" set dev.json PubSub.Topic=job-status PubSub.Retries=3
```

Copy values from one config file to another. You never see the value. Add `:NEW_NAME` to give the key a new name in the target:

```
python "$HOME/.claude/skills/read-config-safely/scripts/set-config-keys.py" copy stg.env dev.json DB_HOST:Db.Host DB_PASSWORD:Db.Password
```

How it works:

- The target must be an env or JSON file, and it must already exist.
- A key that is already there gets its value replaced. A key that is missing is added at the end of an env file, or created in JSON.
- In JSON, write nested keys with dots, such as `PubSub.Topic`. A number part picks an existing list item, such as `Headers.0.Value`. A value that is valid JSON, such as `3`, `true` or `"3"`, is written as that type. Any other value is written as text.
- The file keeps its line endings and its byte order mark. A JSON file keeps its indent, but the script writes the whole file again, so other spacing can change.
- It prints one line per key: `added`, `replaced` or `unchanged`, with the value as the sanitizer would show it. A replaced key also shows the old value, such as `(was <REDACTED>)`.
- If any change fails, it prints `error:` and writes nothing. It refuses a key that appears twice in the file, a value that spans several lines, and a value with a line break going into an env file.
- It refuses a copy that would make a hidden value visible, such as copying `DB_PASSWORD` into a key named `NOTE`. Pick a target key name that looks secret instead, such as one ending in `_PASSWORD` or `_TOKEN`.
- Check the result with the sanitizer when you need to see the whole file.

## What the script hides

- Values whose key name looks secret: password, secret, token, key, cookie, credential, and similar. This includes names that run words together, such as `DBPASS`. Route paths (`/loan`), web URLs without an IP address, and HTTP methods (`GET`) stay visible, because they are not secret. Secrets inside them, such as `?token=...`, are still hidden.
- Values that look like secrets: private key blocks, login tokens (JWTs), cloud and Git tokens, Slack and Discord webhook links, long random strings.
- Login header values that start with `Basic`, `Bearer`, `Digest`, or `Negotiate`, such as `Basic dXNlcjpwYXNz`.
- The `Value` field next to a header name that looks secret, such as `{"Path": "Authorization", "Value": "..."}`. The header fields can be named `Path`, `Name`, or `Header`.
- The password part of connection strings such as `redis://:pass@host` or `user:pass@tcp(host)/db`.
- Secret parts inside longer values, such as `Password=...;` or `?token=...`.
- Secrets inside JSON text stored in a value.
- Any env line it cannot parse. It hides the whole line to stay safe.

## What the script removes

- Any field whose value is a URL with a raw IP address, such as `http://10.0.0.5:8080`. In JSON, an object that holds such a field is removed whole.
- The top-level `RedisUniv` and `Database` blocks (or env lines with those names), in any letter case.

A missing field in the output can mean the script removed it on purpose.

## Enforcement

A check in `~/.claude/settings.json` runs `~/.claude/hooks/block_raw_config_read.py` before every Read, Grep, Bash, and PowerShell call, in every project. It blocks any call that names a `.env` or `.json` file, except these:

- The sanitizer script on one file, with its output piped or saved to a file that is not an env or JSON file.
- The write script `set-config-keys.py`, with its path written out.
- `cat <file>` or `git show <ref>:<file>` piped straight into the sanitizer script with `--stdin`. No redirect such as `>&2` is allowed on the `cat` or `git show` part.
- Commands that show file names but not file contents: `ls`, `stat`, `test`, `file`, `find` (without `-exec`), `wc`, `echo`, a shell `for f in a.env b.env` list, `git status`, `git ls-files`, `git checkout`, and `git diff` with `--stat`, `--name-only`, `--name-status`, `--numstat`, or `--shortstat`.
- `grep` or `rg` when the config file name sits only in the search pattern, such as `git ls-files | grep 'env.*\.json'` or `grep '^\.env' .gitignore`. A grep that searches a config file, or uses `-r` or `-f`, stays blocked.

It still blocks the whole call when the command uses `xargs` or a heredoc (`<<EOF`), when a listed command contains `$(...)` or backticks, or when the part that names the file spans more than one line. When you see "Blocked", run the sanitizer script instead. If the file name sits only in text you write, such as a doc edit through a heredoc, use the Edit or Write tool instead.
