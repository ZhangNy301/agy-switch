# Changelog

## 1.1.4

- Fix the POSIX `agy` proxy shim needlessly rewriting the live credential (macOS Keychain, Linux Secret Service, or token file) on every invocation when the profile JSON (`"refresh_token": "..."`) and `agy`'s compact JSON (`"refresh_token":"..."`) differed only in whitespace around `:`. The shim now extracts and compares only the `refresh_token` value, avoiding clobbering freshly refreshed access tokens and unnecessary Keychain `mdat` mutations

## 1.1.3

- **Linux Secret Service keyring support (#9, thanks @xihale).** On Linux desktops with a reachable D-Bus session and `secret-tool` installed (`libsecret-tools` on Debian/Ubuntu, `libsecret` on Fedora/Arch), `agy-switch` and its proxy shim now read/write `agy`'s OAuth token directly in the Secret Service keyring (`service="gemini"`, `username="antigravity"`, raw JSON) instead of the token file. Headless, SSH, WSL, container, Termux, and `AGY_CLI_FORCE_FILE_TOKEN_STORAGE` setups continue to use the token file; keyring failures degrade cleanly to the token file
- Fix `adopt_live_if_orphan()` skipping first-login adoption when only a leftover `_last.json` snapshot exists (#9)

## 1.1.2

- Fix missing Gemini 5h and weekly quota on current `agy` CLI versions (e.g. Ultra accounts with Gemini 4): update the API `User-Agent` from legacy `antigravity/1.2.9` to `antigravity/cli/<installed-agy-version>` (detected from `agy --version`, falling back to `1.5.26`). Now matches `agy`'s `/usage` output for both 5h and weekly limits across Linux, macOS, and Windows
- Restrict the `retrieveUserQuota` fallback to when `retrieveUserQuotaSummary` itself fails, so accounts without a Claude tier (such as Pro Trial) don't get a spurious Claude bar

## 1.1.1

- Fix missing Gemini 5h quota on accounts where Google's `retrieveUserQuotaSummary` omits the Gemini group (e.g. Ultra): fall back to `retrieveUserQuota` using the account's `cloudaicompanionProject` to populate the 5h remaining fraction and reset countdown (all platforms: Linux, macOS, Windows)
- Add live refresh spinner and completion timestamp (`quota updated HH:MM:SS`) in the interactive TUI when loading or pressing `r`
- Fix quota percentage rounding when usage is just below 100% (`0.995 <= frac < 0.999`): cap at `99%` whenever a reset countdown is shown so it no longer displays `100% ↻...`

## 1.1.0

- **Windows support.** agy on Windows keeps its login in the Credential
  Manager (`gemini:antigravity`, raw token JSON with `id_token_email`).
  agy-switch now reads and writes that item through `advapi32`. Writes drop
  the bulky `id_token`, so the item stays under the 2560-byte cap.
- Interactive picker and proxy manager run on the Windows console (msvcrt
  key input, ANSI turned on, UTF-8 output)
- Proxy shim on Windows: `agy.exe` → `agy.real.exe`, with a small `agy.exe`
  launcher in its place (pip's console-script launcher) that runs a Python
  port of the bash shim, so tools that start `agy` without a shell keep
  working; falls back to `agy.cmd` without pip; repaired after agy updates.
  Shims start Python via `py -3` when available (checked to really run
  Python 3.7+, then remembered in `proxy.json`), and use 8.3 short paths in
  `.cmd` files so non-ASCII user folders work. Where a folder has no 8.3
  name, the `.cmd` is written as UTF-8 and puts the console code page back
  when it exits
- An `agy update` that lands while agy is running moves the busy
  `agy.real.exe` aside and still puts the shim back. The old copy is deleted
  once it exits, and if the move fails agy-switch says so instead of
  silently leaving agy unshimmed
- `py`, `curl`, `tasklist`, `powershell`, `chcp` and `agy` are looked up on
  `PATH` (and in System32) only, never in the current folder, so running
  agy-switch or the shim in an untrusted folder can't start a planted binary
- Proxy credentials reach `curl` through its environment, not its command
  line, where other processes could read them. curl runs with `-q`, so a
  `proxy` line in `~/.curlrc` can't replace the proxy being tested
- Login and logout stop with an error if the Credential Manager refuses to
  remove the current login. If a cancelled login can't put the old one back,
  it says to run `agy-switch use _last`
- Background `tasklist`, `powershell` and `curl` calls no longer flash a
  console window, and a failed `tasklist` no longer stops a running bridge
- Switching stops with an error if the Credential Manager refuses the write,
  instead of falling back to a token file agy on Windows doesn't read
- Fix: client secrets scanned from the agy binary are cut to their fixed
  length (`GOCSPX-` + 28). The open-ended match picked up trailing bytes on
  Windows builds, so every token refresh failed with `invalid_client`
- Switching no longer carries the previous account's `id_token` /
  `id_token_email` over when the new profile has none (all platforms)
- SOCKS bridge on Windows: detached spawn, msvcrt file lock, exclusive port
  bind, and a process check via CIM
- `asw` → Enter on Windows runs agy and waits (exec there would leave the
  shell and agy fighting over the console)
- npm launcher finds Python via `py -3` on Windows; new `install.ps1`, which
  updates the user `PATH` in the registry without flattening `%VAR%` entries
- Emails now also come from `id_token_email` when a token has no `id_token`
- curl probes use the platform null device (System32 `curl.exe` can't write
  `/dev/null`)
- CI smoke tests on Linux, macOS and Windows (`tests/`)

## 1.0.6

- Fix tools run inside agy breaking behind a SOCKS proxy. The shim exported
  the `socks5h://` URL into all six proxy variables, which every process agy
  starts inherits — but `gh` (and any binary built with Go ≤ 1.22) parses
  `socks5h` as a hostname and fails with "error connecting to socks5h" (so
  `gh auth status` even reports the token as invalid), and npm / Node's fetch
  can't use SOCKS at all. For SOCKS proxies the shim now exports a local
  `http://` bridge instead: a small on-demand HTTP proxy on 127.0.0.1 that
  forwards CONNECT and plain-http requests through the SOCKS upstream with
  remote DNS. It requires a random per-install token (no free ride for other
  users of a shared host), keeps its port across restarts so running sessions
  survive, reloads proxy edits live and exits when idle with no agy running.
  SOCKS credentials no longer leak into child environments. If the bridge
  can't start, the shim warns and falls back to the raw SOCKS URL
- New `agy-switch bridge [status|stop]`; `proxy status` shows the bridge
- The shim's network-probe cache tag uses the configured upstream, so it
  stays shared with `agy-switch` itself when the bridge is in use
- A bridge URL in the environment (inside an agy session) is no longer
  "detected" as the user's own proxy by the add-proxy wizard

## 1.0.5

- Fix quota entries silently lost during TUI refresh: each profile refreshed
  on its own thread and every writer did an unsynchronized whole-file
  read-modify-write of meta.json, so the last saver dropped the other
  threads' fresh entries. All meta.json writes now go through a serialized
  update_meta() that re-loads inside the lock and merges into the newest copy
- Retry a transient retrieveUserQuotaSummary failure once (~1s later) instead
  of leaving the quota display blank for a whole TTL cycle; the tier call is
  not retried and partial results are still never cached

## 1.0.4

- macOS: support agy's Keychain credential storage. On GUI desktops agy keeps
  its OAuth token only in the login keychain (generic-password item, service
  "gemini" / account "antigravity", go-keyring base64 envelope) and never
  writes a token file — which made `login` report "no token was written" and
  `ls` show "no accounts yet". agy-switch now reads, watches, writes and
  deletes that item, so login, the picker, switch and logout all work on
  macOS. SSH sessions keep agy's file-based behavior; a keychain that refuses
  access degrades to the token file with a warning instead of a traceback
- Fix a race where the proxy shim re-asserted the previous account on every
  agy start — including the agy launched by `agy-switch login` after it had
  deliberately removed the live credential, resurrecting the old login before
  agy could show the browser flow

## 1.0.3

- Fix account misidentification when adopting a live login whose id_token is
  stale: agy rotates access/refresh tokens on refresh but never rewrites
  id_token, so the cached id_token can name a PREVIOUS account that once
  logged in on the same machine. Adoption now refreshes the token first and
  names the profile from the fresh identity in the refresh response
- The picker re-decodes the displayed email after a quota refresh, so a
  mis-cached identity corrects itself once the token is refreshed

## 1.0.2

- macOS support: agy falls back to the legacy gemini-cli credential
  (`~/.gemini/oauth_creds.json`, flat format) when its own token file is
  absent — agy-switch now reads/writes both paths, converting formats as
  needed. Fixes "login not completed" and the phantom already-logged-in
  account on such installs
- First run on a machine where agy is already logged in adopts that login as
  the first profile instead of showing "no accounts yet"
- Network self-check now honors the user's own env proxy (`HTTPS_PROXY` etc.)
  instead of probing direct and crying "unreachable"; path tagging
  distinguishes agy-switch proxy / env proxy / direct (shim included)

## 1.0.1

- Fix crash on macOS when pressing Ctrl-C inside the proxy add/edit prompts:
  the npm launcher exited on SIGINT before the Python process, the shell
  reclaimed the terminal, and the next tty read failed with EIO — leaving the
  screen stuck in the alt buffer. The launcher now forwards signals and
  outlives the child; tty reads/restores are EIO-safe
- Ctrl-C (`^C`) now quits the proxy manager and field editor
- `login` checks the network first and warns (with a proxy hint) when Google
  APIs are unreachable or the IP region is unsupported, instead of letting
  the browser callback hang silently

## 1.0.0

Initial public release.

- Interactive account picker (`agy-switch` / `asw`) with live quota display:
  Gemini and Claude 5-hour / weekly limits, subscription tier, last-active time
- `login` / `use` / `rename` / `logout` account management (profiles are
  snapshots of agy's OAuth token; switching restores a snapshot)
- Auto-correction when a still-running agy overwrites the live token of
  another account
- `proxy` manager: multiple proxies, interactive TUI (add / edit / rename /
  delete / toggle / re-probe), auto protocol detection (https / socks5h /
  http, raced against agy's real endpoint), exit-region and IP-type probe
  (hosting / residential / mobile), expiry with optional direct fallback
- Network self-check: warns when Google APIs are unreachable or the current
  IP region is unsupported by Google AI
- `agy` shim that injects the active proxy into every agy run
