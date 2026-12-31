"""Linux / macOS smoke test: CLI basics + drive the TUI through a real pty.
Runs against a throwaway HOME — never touches a real agy login."""
import base64, json, os, pty, select, subprocess, sys, tempfile, time

SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bin", "agy-switch")
home = tempfile.mkdtemp()
os.makedirs(f"{home}/.local/share/agy-switch/profiles", exist_ok=True)
os.makedirs(f"{home}/.gemini/antigravity-cli", exist_ok=True)
# SSH_CONNECTION: keep macOS runners on the token file, away from the login keychain
env = dict(os.environ, HOME=home, SSH_CONNECTION="1", AGY_SWITCH_GEO_URL="http://127.0.0.1:9/")


def jwt(email):
    b = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).decode().rstrip("=")
    return f"{b({'alg': 'none'})}.{b({'email': email})}.sig"


for name in ("alice", "bob"):
    t = {"token": {"access_token": "x", "refresh_token": "rt-" + name,
                   "expiry": "2099-01-01T00:00:00Z"}, "id_token": jwt(name + "@ex.com")}
    json.dump(t, open(f"{home}/.local/share/agy-switch/profiles/{name}.json", "w"))
json.dump(json.load(open(f"{home}/.local/share/agy-switch/profiles/alice.json")),
          open(f"{home}/.gemini/antigravity-cli/antigravity-oauth-token", "w"))


def run(*a):
    r = subprocess.run([sys.executable, SCRIPT, *a], env=env, capture_output=True, text=True, timeout=60)
    return r.returncode, r.stdout + r.stderr


ok = True
def check(name, cond):
    global ok
    print(("PASS " if cond else "FAIL ") + name)
    ok &= bool(cond)


check("--version", run("--version")[1].startswith("agy-switch"))
check("ls lists both", all(n in run("ls")[1] for n in ("alice", "bob")))
check("use bob", run("use", "bob")[0] == 0)
live = json.load(open(f"{home}/.gemini/antigravity-cli/antigravity-oauth-token"))
check("live token is bob", live["token"]["refresh_token"] == "rt-bob")

# TUI through a pty: down-arrow (wraps to alice), then Enter -> switches to alice
env2 = dict(env, PATH="/usr/bin:/bin")  # no agy on PATH -> prints message instead of exec
pid, fd = pty.fork()
if pid == 0:
    os.execve(sys.executable, [sys.executable, SCRIPT], env2)
out = b""
def drain(t):
    global out
    end = time.time() + t
    while time.time() < end:
        r, _, _ = select.select([fd], [], [], 0.1)
        if r:
            try:
                out += os.read(fd, 65536)
            except OSError:
                return
drain(3)
os.write(fd, b"\x1b[B")
drain(0.5)
os.write(fd, b"\r")
drain(3)
os.waitpid(pid, 0)
text = out.decode(errors="replace")
check("TUI rendered", "agy-switch" in text and "bob" in text)
check("TUI switched to alice", "switched to 'alice'" in text)
live = json.load(open(f"{home}/.gemini/antigravity-cli/antigravity-oauth-token"))
check("live token is alice", live["token"]["refresh_token"] == "rt-alice")

# Unit checks for _agy_user_agent(), fetch_quota() fallback + bucket_cell() rounding
import importlib.machinery, importlib.util
_loader = importlib.machinery.SourceFileLoader("agy_switch_mod", SCRIPT)
_spec = importlib.util.spec_from_loader("agy_switch_mod", _loader)
_m = importlib.util.module_from_spec(_spec)
_loader.exec_module(_m)

# 0. _agy_user_agent() uses `antigravity/cli/<ver>` (detected from agy --version, or fallback)
_orig_real_bin = _m.real_agy_binary
_fake_agy = os.path.join(home, "fake-agy")
open(_fake_agy, "w").write("#!/bin/sh\necho 1.9.42\n")
os.chmod(_fake_agy, 0o755)
try:
    _m._AGY_UA = None
    _m.real_agy_binary = lambda: _fake_agy
    check("_agy_user_agent detects installed agy version", _m._agy_user_agent() == "antigravity/cli/1.9.42")
    _m._AGY_UA = None
    _m.real_agy_binary = lambda: None
    check("_agy_user_agent falls back to antigravity/cli/<default>",
          _m._agy_user_agent().startswith("antigravity/cli/"))
finally:
    _m._AGY_UA = None
    _m.real_agy_binary = _orig_real_bin

# 1. retrieveUserQuotaSummary fails -> falls back to retrieveUserQuota
_calls = []
def _fake_post_summary_fail(token, endpoint, payload=None):
    _calls.append((endpoint, payload))
    if endpoint == "/v1internal:loadCodeAssist":
        return {"paidTier": {"id": "g1-ultra-lite-tier"}, "cloudaicompanionProject": "aicode-consumers"}
    if endpoint == "/v1internal:retrieveUserQuotaSummary":
        raise OSError("summary unavailable")
    if endpoint == "/v1internal:retrieveUserQuota":
        return {"buckets": [
            {"modelId": "gemini-4-hydrogen-sonar", "remainingFraction": 0.96, "resetTime": "2099-01-01T05:00:00Z"},
            {"modelId": "gemini-3-flash", "remainingFraction": 0.98, "resetTime": "2099-01-01T05:00:00Z"},
            {"modelId": "tab_flash_lite_preview", "remainingFraction": 1.0},
        ]}
    raise AssertionError(f"unexpected endpoint {endpoint}")

_orig_post = _m.post
_orig_sleep = _m.time.sleep
_m.time.sleep = lambda _: None
_m.post = _fake_post_summary_fail
try:
    _q = _m.fetch_quota("fake-token")
finally:
    _m.post = _orig_post
    _m.time.sleep = _orig_sleep
check("fetch_quota fallback fills gemini_5h when summary fails",
      _q.get("tier") == "Ultra" and _q.get("gemini_5h") == 0.96
      and _q.get("gemini_5h_reset") == "2099-01-01T05:00:00Z"
      and _q.get("host") == _m.CLOUDCODE)

# 2. retrieveUserQuotaSummary succeeds (even with 1 group like Pro Trial) -> trusts summary, no fallback
_calls2 = []
def _fake_post_pro_trial(token, endpoint, payload=None):
    _calls2.append(endpoint)
    if endpoint == "/v1internal:loadCodeAssist":
        return {"paidTier": {"id": "g1-pro-tier"}, "cloudaicompanionProject": "aicode-consumers"}
    if endpoint == "/v1internal:retrieveUserQuotaSummary":
        return {"groups": [
            {"displayName": "Gemini Models", "buckets": [
                {"window": "5h", "remainingFraction": 0.99},
                {"window": "weekly", "remainingFraction": 0.98},
            ]},
        ]}
    raise AssertionError(f"should not call {endpoint}")

_m.post = _fake_post_pro_trial
try:
    _q2 = _m.fetch_quota("fake-token")
finally:
    _m.post = _orig_post
check("fetch_quota trusts summary groups without fallback",
      _q2.get("gemini_5h") == 0.99 and _q2.get("gemini_weekly") == 0.98
      and "claude_5h" not in _q2 and "/v1internal:retrieveUserQuota" not in _calls2)

# 3. bucket_cell never shows 100% together with a reset countdown
_cell_used = _m.bucket_cell({"gemini_5h": 0.996, "gemini_5h_reset": "2099-01-01T05:00:00Z"}, "gemini_5h")
_cell_full = _m.bucket_cell({"gemini_5h": 1.0, "gemini_5h_reset": "2099-01-01T05:00:00Z"}, "gemini_5h")
check("bucket_cell caps <0.999 at 99% with countdown", "99%" in _cell_used and "↻" in _cell_used)
check("bucket_cell shows 100% without countdown when full", "100%" in _cell_full and "↻" not in _cell_full)

# 4. Linux Secret Service detection + CRUD (mocked)
_orig_win, _orig_linux = _m.IS_WIN, _m.IS_LINUX
_orig_ssh, _orig_dbus = _m.ssh_detected, _m._linux_has_dbus
_orig_bypass = _m._linux_keyring_bypassed
_orig_which, _orig_st_run = _m.which_cmd, _m._st_run
_orig_live = _m.LIVE
try:
    _m.IS_WIN, _m.IS_LINUX = False, True
    _m.ssh_detected = lambda: False
    _m._linux_keyring_bypassed = lambda: False
    _m._linux_has_dbus = lambda: True
    _m.which_cmd = lambda cmd: "/usr/bin/secret-tool" if cmd == "secret-tool" else None
    _m._USE_KC = None
    check("linux use_keychain enabled with dbus + secret-tool", _m.use_keychain() is True)
    check("linux kc_store_name", _m.kc_store_name() == "Linux Secret Service")

    _m.ssh_detected = lambda: True
    _m._USE_KC = None
    check("linux use_keychain disabled over SSH", _m.use_keychain() is False)

    _m.ssh_detected = lambda: False
    _m._linux_has_dbus = lambda: False
    _m._USE_KC = None
    check("linux use_keychain disabled without dbus", _m.use_keychain() is False)

    _m._linux_has_dbus = lambda: True
    _m.which_cmd = lambda cmd: None
    _m._USE_KC = None
    check("linux use_keychain disabled without secret-tool", _m.use_keychain() is False)

    # Bypass conditions: WSL, Termux, AGY_CLI_FORCE_FILE_TOKEN_STORAGE
    _m.which_cmd = lambda cmd: "/usr/bin/secret-tool" if cmd == "secret-tool" else None
    _m._linux_keyring_bypassed = _orig_bypass
    _bypass_keys = ("WSL_DISTRO_NAME", "WSL_INTEROP", "TERMUX_VERSION", "AGY_CLI_FORCE_FILE_TOKEN_STORAGE")
    _saved_bypass = {k: os.environ.get(k) for k in _bypass_keys}
    try:
        for k in _bypass_keys:
            os.environ.pop(k, None)
        if not (os.path.exists("/.dockerenv") or os.path.exists("/run/.containerenv")):
            _m._USE_KC = None
            check("linux use_keychain enabled when no bypass env set", _m.use_keychain() is True)
        for k, val in (("WSL_DISTRO_NAME", "Ubuntu"), ("WSL_INTEROP", "/run/WSL/1"),
                       ("TERMUX_VERSION", "0.118"), ("AGY_CLI_FORCE_FILE_TOKEN_STORAGE", "1")):
            os.environ[k] = val
            _m._USE_KC = None
            check(f"linux use_keychain disabled when {k} set", _m.use_keychain() is False)
            os.environ.pop(k, None)
        os.environ["AGY_CLI_FORCE_FILE_TOKEN_STORAGE"] = "0"
        check("_force_file_storage false for '0'", _m._force_file_storage() is False)
    finally:
        for k, v in _saved_bypass.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    # _linux_has_dbus checks DBUS_SESSION_BUS_ADDRESS and $XDG_RUNTIME_DIR/bus
    _m._linux_has_dbus = _orig_dbus
    _saved_env = {k: os.environ.get(k) for k in ("DBUS_SESSION_BUS_ADDRESS", "XDG_RUNTIME_DIR")}
    try:
        os.environ.pop("DBUS_SESSION_BUS_ADDRESS", None)
        _fake_xdg = os.path.join(home, "xdg")
        os.makedirs(_fake_xdg, exist_ok=True)
        os.environ["XDG_RUNTIME_DIR"] = _fake_xdg
        check("_linux_has_dbus false when bus absent", _m._linux_has_dbus() is False)
        open(os.path.join(_fake_xdg, "bus"), "w").close()
        check("_linux_has_dbus true via XDG_RUNTIME_DIR/bus", _m._linux_has_dbus() is True)
        os.environ.pop("XDG_RUNTIME_DIR", None)
        os.environ["DBUS_SESSION_BUS_ADDRESS"] = "unix:path=/tmp/fake"
        check("_linux_has_dbus true via DBUS_SESSION_BUS_ADDRESS", _m._linux_has_dbus() is True)
    finally:
        for k, v in _saved_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    # kc_read_raw / kc_read_cred / kc_write / kc_delete + arg & raw JSON assertions
    _store = {}
    _st_calls = []
    _expected_lookup = ["lookup", "--", "service", "gemini", "username", "antigravity"]
    _expected_store = ["store", "--label", "Password for 'antigravity' on 'gemini'",
                       "--", "service", "gemini", "username", "antigravity"]
    _expected_clear = ["clear", "--", "service", "gemini", "username", "antigravity"]
    def _fake_st(args, stdin=None):
        _st_calls.append((list(args), stdin))
        cmd = args[0]
        if cmd == "lookup":
            if "k" in _store:
                return 0, _store["k"] + "\n", ""
            return 1, "", ""
        if cmd == "store":
            _store["k"] = stdin
            return 0, "", ""
        if cmd == "clear":
            if _store.pop("k", None) is None:
                return 1, "", ""
            return 0, "", ""
        return 1, "", "unexpected"

    _m._st_run = _fake_st
    _m.KC_DEGRADED = ""
    check("linux kc_read_raw absent is clean", _m.kc_read_raw() is None and _m.KC_DEGRADED == "")
    check("linux lookup args use -- and service/username", _st_calls[-1][0] == _expected_lookup)
    check("linux kc_delete absent returns True", _m.kc_delete() is True and _m.KC_DEGRADED == "")
    check("linux clear args use -- and service/username", _st_calls[-1][0] == _expected_clear)
    _tok = {"token": {"refresh_token": "rt-linux-1", "access_token": "at-1"}, "id_token_email": "u@ex.com"}
    check("linux kc_write round-trips", _m.kc_write(_tok) is True and _m.KC_DEGRADED == "")
    _store_call = [c for c in _st_calls if c[0][0] == "store"][-1]
    check("linux store args use --label and --", _store_call[0] == _expected_store)
    check("linux store writes raw JSON (no go-keyring-base64 prefix)",
          not _store_call[1].startswith("go-keyring-base64:")
          and json.loads(_store_call[1])["token"]["refresh_token"] == "rt-linux-1")
    _got, _style = _m.kc_read_cred()
    check("linux kc_read_cred returns written token", _style == "keychain" and _got["token"]["refresh_token"] == "rt-linux-1")
    check("linux kc_delete removes item", _m.kc_delete() is True and _m.kc_read_raw() is None)

    # Reject >= 8192-byte payloads before calling secret-tool store
    _st_calls.clear()
    _m.KC_DEGRADED = ""
    _big_tok = {"token": {"refresh_token": "rt-big", "access_token": "a" * 9000}}
    check("linux kc_write rejects >= 8192 byte payload",
          _m.kc_write(_big_tok) is False
          and "8192" in _m.KC_DEGRADED
          and not any(c[0][0] == "store" for c in _st_calls))

    # Error degradation when stderr is non-empty or rc != 1 on clear
    _m._st_run = lambda args, stdin=None: (1, "", "Cannot autolaunch D-Bus")
    _m.KC_DEGRADED = ""
    check("linux kc_read_raw error sets KC_DEGRADED", _m.kc_read_raw() is None and "D-Bus" in _m.KC_DEGRADED)
    _m.KC_DEGRADED = ""
    check("linux kc_delete error returns False", _m.kc_delete() is False and "D-Bus" in _m.KC_DEGRADED)
    _m._st_run = lambda args, stdin=None: (2, "", "")
    _m.KC_DEGRADED = ""
    check("linux kc_delete non-1 rc with empty stderr returns False",
          _m.kc_delete() is False and "exited 2" in _m.KC_DEGRADED)

    # kc_write failure degrades cleanly in write_live and creates missing LIVE parent dir
    _m._st_run = lambda args, stdin=None: (1, "", "Cannot autolaunch D-Bus")
    _m.KC_DEGRADED = ""
    _deg_dir = os.path.join(tempfile.mkdtemp(), "nested", "antigravity-cli")
    _m.LIVE = os.path.join(_deg_dir, "antigravity-oauth-token")
    _m.write_live(_tok, _m.KEYCHAIN_LOC, "keychain")
    check("linux write_live degrades to LIVE and creates missing parent dir",
          os.path.isfile(_m.LIVE)
          and json.load(open(_m.LIVE))["token"]["refresh_token"] == "rt-linux-1"
          and "D-Bus" in _m.KC_DEGRADED)
finally:
    _m.IS_WIN, _m.IS_LINUX = _orig_win, _orig_linux
    _m.ssh_detected, _m._linux_has_dbus = _orig_ssh, _orig_dbus
    _m._linux_keyring_bypassed = _orig_bypass
    _m.which_cmd, _m._st_run = _orig_which, _orig_st_run
    _m.LIVE = _orig_live
    _m._USE_KC = None
    _m.KC_DEGRADED = ""

# 4b. SHIM_TEMPLATE Linux Secret Service re-assertion (runs on Linux hosts outside containers)
if sys.platform.startswith("linux") and not (os.path.exists("/.dockerenv") or os.path.exists("/run/.containerenv")):
    _sh_home = tempfile.mkdtemp()
    _sh_bin = os.path.join(_sh_home, "bin")
    os.makedirs(_sh_bin, exist_ok=True)
    os.makedirs(f"{_sh_home}/.local/share/agy-switch/profiles", exist_ok=True)
    _sh_prof = {"token": {"access_token": "at-shim", "refresh_token": "rt-shim-1"}, "id_token_email": "s@ex.com"}
    json.dump(_sh_prof, open(f"{_sh_home}/.local/share/agy-switch/profiles/s1.json", "w"))
    open(f"{_sh_home}/.local/share/agy-switch/current", "w").write("s1")
    _sh_real = os.path.join(_sh_bin, "agy-real")
    open(_sh_real, "w").write("#!/bin/sh\nexit 0\n")
    os.chmod(_sh_real, 0o755)
    _st_log = os.path.join(_sh_home, "st.log")
    _st_val = os.path.join(_sh_home, "st.val")
    _fake_st_bin = os.path.join(_sh_bin, "secret-tool")
    open(_fake_st_bin, "w").write(
        "#!/bin/sh\n"
        f"printf '%s\\n' \"$*\" >> {_st_log}\n"
        "if [ \"$1\" = \"lookup\" ]; then\n"
        f"  [ -f {_st_val} ] && cat {_st_val} && exit 0\n"
        "  exit 1\n"
        "elif [ \"$1\" = \"store\" ]; then\n"
        f"  cat > {_st_val}\n"
        "  exit 0\n"
        "fi\n"
        "exit 1\n"
    )
    os.chmod(_fake_st_bin, 0o755)
    _shim_path = os.path.join(_sh_bin, "agy")
    open(_shim_path, "w").write(
        _m.SHIM_TEMPLATE
        .replace("@MARKER@", _m.SHIM_MARKER)
        .replace("@REAL@", _sh_real)
        .replace("@PROXY@", "")
        .replace("@NAME@", "")
        .replace("@EXPIRES@", "0")
        .replace("@CHECK@", "0")
        .replace("@SOCKS@", "0")
        .replace("@AGYSW@", SCRIPT)
    )
    os.chmod(_shim_path, 0o755)
    _sh_env = {"HOME": _sh_home, "PATH": f"{_sh_bin}:/usr/bin:/bin",
               "DBUS_SESSION_BUS_ADDRESS": "unix:path=/tmp/fake"}
    _sh_tok = f"{_sh_home}/.gemini/antigravity-cli/antigravity-oauth-token"
    subprocess.run([_shim_path], env=_sh_env, check=True, timeout=15)
    _st_stored = open(_st_val).read() if os.path.isfile(_st_val) else ""
    check("shim linux stores raw JSON in Secret Service without creating $TOK",
          not os.path.exists(_sh_tok)
          and not _st_stored.startswith("go-keyring-base64:")
          and json.loads(_st_stored)["token"]["refresh_token"] == "rt-shim-1")
    # If $TOK already exists with a stale token, shim mirrors to $TOK on re-assert
    os.makedirs(os.path.dirname(_sh_tok), exist_ok=True)
    json.dump({"token": {"refresh_token": "rt-old"}}, open(_sh_tok, "w"))
    os.remove(_st_val)
    subprocess.run([_shim_path], env=_sh_env, check=True, timeout=15)
    check("shim linux mirrors existing $TOK when re-asserting keyring",
          json.load(open(_sh_tok))["token"]["refresh_token"] == "rt-shim-1")
    # Compact live JSON with the same refresh_token must NOT trigger a rewrite
    open(_st_log, "w").close()
    open(_st_val, "w").write(json.dumps(
        {"token": {"access_token": "at-fresh", "refresh_token": "rt-shim-1"}},
        separators=(",", ":"),
    ))
    subprocess.run([_shim_path], env=_sh_env, check=True, timeout=15)
    check("shim linux skips Secret Service rewrite when compact refresh_token matches",
          "store" not in open(_st_log).read()
          and json.loads(open(_st_val).read())["token"]["access_token"] == "at-fresh")
    # Different refresh_token still triggers re-assert rewrite
    open(_st_log, "w").close()
    open(_st_val, "w").write(json.dumps(
        {"token": {"access_token": "at-other", "refresh_token": "rt-other"}},
        separators=(",", ":"),
    ))
    subprocess.run([_shim_path], env=_sh_env, check=True, timeout=15)
    check("shim linux rewrites Secret Service when refresh_token differs",
          "store" in open(_st_log).read()
          and json.loads(open(_st_val).read())["token"]["refresh_token"] == "rt-shim-1")
    # WSL bypasses Secret Service and writes $TOK directly
    os.remove(_st_val)
    os.remove(_sh_tok)
    subprocess.run([_shim_path], env=dict(_sh_env, WSL_DISTRO_NAME="Ubuntu"), check=True, timeout=15)
    check("shim linux bypasses Secret Service in WSL and writes $TOK",
          not os.path.exists(_st_val)
          and json.load(open(_sh_tok))["token"]["refresh_token"] == "rt-shim-1")

# 4c. SHIM_TEMPLATE refresh_token whitespace-insensitive comparison (file fallback + macOS Keychain)
_rt_home = tempfile.mkdtemp()
_rt_bin = os.path.join(_rt_home, "bin")
os.makedirs(_rt_bin, exist_ok=True)
os.makedirs(f"{_rt_home}/.local/share/agy-switch/profiles", exist_ok=True)
os.makedirs(f"{_rt_home}/.gemini/antigravity-cli", exist_ok=True)
open(f"{_rt_home}/.local/share/agy-switch/.netcheck", "w").write(f"{int(time.time())} 1 US D\n")
_rt_prof = {"token": {"access_token": "at-shim", "refresh_token": "1//0abc-DEF_123:xyz"}, "id_token_email": "r@ex.com"}
# Standard json.dump writes `"refresh_token": "..."` (with space after colon)
json.dump(_rt_prof, open(f"{_rt_home}/.local/share/agy-switch/profiles/r1.json", "w"))
open(f"{_rt_home}/.local/share/agy-switch/current", "w").write("r1")
_rt_real = os.path.join(_rt_bin, "agy-real")
open(_rt_real, "w").write("#!/bin/sh\nexit 0\n")
os.chmod(_rt_real, 0o755)
_rt_shim = os.path.join(_rt_bin, "agy")
open(_rt_shim, "w").write(
    _m.SHIM_TEMPLATE
    .replace("@MARKER@", _m.SHIM_MARKER)
    .replace("@REAL@", _rt_real)
)
os.chmod(_rt_shim, 0o755)
_rt_tok = f"{_rt_home}/.gemini/antigravity-cli/antigravity-oauth-token"
_rt_env_file = {"HOME": _rt_home, "PATH": f"{_rt_bin}:/usr/bin:/bin",
                "AGY_CLI_FORCE_FILE_TOKEN_STORAGE": "1"}
# Compact JSON (`"refresh_token":"..."`) with same token -> must NOT overwrite
open(_rt_tok, "w").write(json.dumps(
    {"token": {"access_token": "at-fresh", "refresh_token": "1//0abc-DEF_123:xyz"}},
    separators=(",", ":"),
))
subprocess.run([_rt_shim], env=_rt_env_file, check=True, timeout=15)
check("shim file fallback skips rewrite when compact refresh_token matches spaced profile",
      json.load(open(_rt_tok))["token"]["access_token"] == "at-fresh")
# Different refresh_token -> MUST re-assert profile
open(_rt_tok, "w").write(json.dumps(
    {"token": {"access_token": "at-other", "refresh_token": "1//0different"}},
    separators=(",", ":"),
))
subprocess.run([_rt_shim], env=_rt_env_file, check=True, timeout=15)
_rt_after = json.load(open(_rt_tok))
check("shim file fallback rewrites when refresh_token differs",
      _rt_after["token"]["refresh_token"] == "1//0abc-DEF_123:xyz"
      and _rt_after["token"]["access_token"] == "at-shim")
# Empty refresh_token in profile -> must NOT overwrite live token
json.dump({"token": {"access_token": "at-empty", "refresh_token": ""}},
          open(f"{_rt_home}/.local/share/agy-switch/profiles/r-empty.json", "w"))
open(f"{_rt_home}/.local/share/agy-switch/current", "w").write("r-empty")
open(_rt_tok, "w").write(json.dumps(
    {"token": {"access_token": "at-keep", "refresh_token": "1//0keep"}},
    separators=(",", ":"),
))
subprocess.run([_rt_shim], env=_rt_env_file, check=True, timeout=15)
check("shim ignores empty refresh_token in profile",
      json.load(open(_rt_tok))["token"]["refresh_token"] == "1//0keep")
open(f"{_rt_home}/.local/share/agy-switch/current", "w").write("r1")

if sys.platform == "darwin":
    _kc_log = os.path.join(_rt_home, "kc.log")
    _kc_val = os.path.join(_rt_home, "kc.val")
    _fake_sec = os.path.join(_rt_bin, "security")
    open(_fake_sec, "w").write(
        "#!/bin/sh\n"
        f"printf '%s\\n' \"$*\" >> {_kc_log}\n"
        "if [ \"$1\" = \"find-generic-password\" ]; then\n"
        f"  [ -f {_kc_val} ] && cat {_kc_val} && exit 0\n"
        "  exit 44\n"
        "elif [ \"$1\" = \"-i\" ]; then\n"
        "  read -r line\n"
        f"  printf '%s' \"${{line##*-w }}\" > {_kc_val}\n"
        "  exit 0\n"
        "fi\n"
        "exit 1\n"
    )
    os.chmod(_fake_sec, 0o755)
    _rt_env_mac = {"HOME": _rt_home, "PATH": f"{_rt_bin}:/usr/bin:/bin"}
    _compact_same = json.dumps(
        {"token": {"access_token": "at-fresh", "refresh_token": "1//0abc-DEF_123:xyz"}},
        separators=(",", ":"),
    ).encode()
    open(_kc_val, "w").write("go-keyring-base64:" + base64.b64encode(_compact_same).decode())
    open(_kc_log, "w").close()
    subprocess.run([_rt_shim], env=_rt_env_mac, check=True, timeout=15)
    check("shim darwin skips keychain rewrite when compact refresh_token matches spaced profile",
          "-i" not in open(_kc_log).read())
    _compact_diff = json.dumps(
        {"token": {"access_token": "at-other", "refresh_token": "1//0different"}},
        separators=(",", ":"),
    ).encode()
    open(_kc_val, "w").write("go-keyring-base64:" + base64.b64encode(_compact_diff).decode())
    open(_kc_log, "w").close()
    subprocess.run([_rt_shim], env=_rt_env_mac, check=True, timeout=15)
    _kc_raw = open(_kc_val).read()
    _kc_dec = json.loads(base64.b64decode(_kc_raw.split("go-keyring-base64:", 1)[1]).decode())
    check("shim darwin rewrites keychain when refresh_token differs",
          "-i" in open(_kc_log).read()
          and _kc_dec["token"]["refresh_token"] == "1//0abc-DEF_123:xyz")

# 5. adopt_live_if_orphan ignores leftover _last.json
_adopt_home = tempfile.mkdtemp()
_orig_store, _orig_profiles, _orig_meta, _orig_cur = _m.STORE, _m.PROFILES, _m.META_FILE, _m.CURRENT
_orig_live_cred, _orig_ensure, _orig_quota = _m.live_cred, _m.ensure_fresh_token, _m.quota_for_profile
try:
    _m.STORE = os.path.join(_adopt_home, "store")
    _m.PROFILES = os.path.join(_m.STORE, "profiles")
    _m.META_FILE = os.path.join(_m.STORE, "meta.json")
    _m.CURRENT = os.path.join(_m.STORE, "current")
    os.makedirs(_m.PROFILES, exist_ok=True)
    _last_tok = {"token": {"refresh_token": "rt-old"}, "id_token": jwt("old@ex.com")}
    json.dump(_last_tok, open(os.path.join(_m.PROFILES, "_last.json"), "w"))
    _live_tok = {"token": {"refresh_token": "rt-new"}, "id_token": jwt("new@ex.com")}
    _m.live_cred = lambda: ("keychain://gemini/antigravity", _live_tok, "keychain")
    _m.ensure_fresh_token = lambda path, force=False: None
    _m.quota_for_profile = lambda name: None
    _adopted = _m.adopt_live_if_orphan()
    check("adopt_live_if_orphan ignores _last.json",
          _adopted == "new" and os.path.isfile(os.path.join(_m.PROFILES, "new.json")))
finally:
    _m.STORE, _m.PROFILES, _m.META_FILE, _m.CURRENT = _orig_store, _orig_profiles, _orig_meta, _orig_cur
    _m.live_cred, _m.ensure_fresh_token, _m.quota_for_profile = _orig_live_cred, _orig_ensure, _orig_quota

# 6. agy 1.6+ slotted credentials: login must see and clear every store,
# not only the legacy keychain item. Fake keychain — never the login keychain.
_slot_home = tempfile.mkdtemp()
_slot_cli = os.path.join(_slot_home, ".gemini", "antigravity-cli")
os.makedirs(_slot_cli, exist_ok=True)
_slot_saved = {
    "LIVE": _m.LIVE,
    "LIVE_UNIFIED": _m.LIVE_UNIFIED,
    "LEGACY_LIVE": _m.LEGACY_LIVE,
    "UNIFIED_SESSION": _m.UNIFIED_SESSION,
    "UNIFIED_SESSION_FILE": _m.UNIFIED_SESSION_FILE,
    "_kc_run": _m._kc_run,
    "use_keychain": _m.use_keychain,
    "KC_DEGRADED": _m.KC_DEGRADED,
}
_m.LIVE = os.path.join(_slot_cli, "antigravity-oauth-token")
_m.LIVE_UNIFIED = os.path.join(_slot_cli, "antigravity-oauth-token-unified")
_m.LEGACY_LIVE = os.path.join(_slot_home, ".gemini", "oauth_creds.json")
_m.UNIFIED_SESSION = os.path.join(_slot_home, ".gemini", "antigravity-unified-session")
_m.UNIFIED_SESSION_FILE = os.path.join(_slot_cli, "antigravity-oauth-token-unified-session")
open(_m.UNIFIED_SESSION, "w").close()
os.chmod(_m.UNIFIED_SESSION, 0o600)
_kc_db = {}

def _fake_security(args, stdin=None):
    if args == ["-i"]:
        parts = (stdin or "").strip().split()
        svc = parts[parts.index("-s") + 1]
        acct = parts[parts.index("-a") + 1]
        _kc_db[(svc, acct)] = parts[parts.index("-w") + 1]
        return 0, "", ""
    if args and args[0] == "find-generic-password":
        key = (args[args.index("-s") + 1], args[args.index("-a") + 1])
        blob = _kc_db.get(key)
        if blob is None:
            return 44, "", "The specified item could not be found in the keychain.\n"
        return 0, blob + "\n", ""
    if args and args[0] == "delete-generic-password":
        key = (args[args.index("-s") + 1], args[args.index("-a") + 1])
        if _kc_db.pop(key, None) is None:
            return 44, "", "The specified item could not be found in the keychain.\n"
        return 0, "", ""
    return 1, "", "unexpected security args"

def _slot_tok(rt, email):
    return {"token": {"access_token": "x", "refresh_token": rt,
                       "expiry": "2099-01-01T00:00:00Z"}, "id_token": jwt(email)}

try:
    _m._kc_run = _fake_security
    _m.KC_DEGRADED = ""
    _m.use_keychain = lambda: True
    check("unified marker selects the unified slot", _m.unified_session_active() is True)
    check("kc_write unified account round-trips",
          _m.kc_write(_slot_tok("rt-unified", "unified@ex.com"), _m.KEYCHAIN_ACCOUNT_UNIFIED) is True)
    check("kc_write legacy account stays separate",
          _m.kc_write(_slot_tok("rt-legacy", "legacy@ex.com"), _m.KEYCHAIN_ACCOUNT_LEGACY) is True)
    json.dump(_slot_tok("rt-file", "file@ex.com"), open(_m.LIVE, "w"))
    json.dump(_slot_tok("rt-ufile", "ufile@ex.com"), open(_m.LIVE_UNIFIED, "w"))
    json.dump({"access_token": "x", "refresh_token": "rt-oauth", "token_type": "Bearer"},
              open(_m.LEGACY_LIVE, "w"))
    _loc, _live, _style = _m.live_cred()
    check("live_cred reads unified keychain, not the legacy file",
          _loc.endswith("/" + _m.KEYCHAIN_ACCOUNT_UNIFIED)
          and _live["token"]["refresh_token"] == "rt-unified")
    _entries = _m.collect_cred_entries()
    _rts = {_e["token"]["token"]["refresh_token"] for _e in _entries}
    check("login collection includes every fallback store",
          _rts == {"rt-unified", "rt-legacy", "rt-file", "rt-ufile", "rt-oauth"})
    _cleared, _failed = _m.clear_stored_credentials(_entries)
    _loc2, _live2, _style2 = _m.live_cred()
    check("clearing every store leaves agy with nothing to reuse",
          _failed is None and _live2 is None and _kc_db == {}
          and not os.path.exists(_m.LIVE) and not os.path.exists(_m.LIVE_UNIFIED)
          and not os.path.exists(_m.LEGACY_LIVE)
          and os.path.isfile(_m.UNIFIED_SESSION))
    check("failed login restores each stashed store",
          _m.restore_stored_credentials(_cleared)
          and _m.kc_read_cred(_m.KEYCHAIN_ACCOUNT_UNIFIED)[0]["token"]["refresh_token"] == "rt-unified"
          and _m.kc_read_cred(_m.KEYCHAIN_ACCOUNT_LEGACY)[0]["token"]["refresh_token"] == "rt-legacy"
          and json.load(open(_m.LIVE))["token"]["refresh_token"] == "rt-file"
          and json.load(open(_m.LIVE_UNIFIED))["token"]["refresh_token"] == "rt-ufile"
          and json.load(open(_m.LEGACY_LIVE))["refresh_token"] == "rt-oauth")
    os.remove(_m.UNIFIED_SESSION)
    _loc3, _live3, _style3 = _m.live_cred()
    check("without the marker, live_cred stays on the legacy keychain item",
          _m.unified_session_active() is False
          and _loc3.endswith("/" + _m.KEYCHAIN_ACCOUNT_LEGACY)
          and _live3["token"]["refresh_token"] == "rt-legacy")
    # file-only mode follows the marker beside the token file
    _m.use_keychain = lambda: False
    open(_m.UNIFIED_SESSION_FILE, "w").close()
    _loc4, _live4, _style4 = _m.live_cred()
    check("file-only mode with the unified marker reads the unified token file",
          _m.unified_session_active() is True and _loc4 == _m.LIVE_UNIFIED
          and _live4["token"]["refresh_token"] == "rt-ufile")
finally:
    _m.LIVE = _slot_saved["LIVE"]
    _m.LIVE_UNIFIED = _slot_saved["LIVE_UNIFIED"]
    _m.LEGACY_LIVE = _slot_saved["LEGACY_LIVE"]
    _m.UNIFIED_SESSION = _slot_saved["UNIFIED_SESSION"]
    _m.UNIFIED_SESSION_FILE = _slot_saved["UNIFIED_SESSION_FILE"]
    _m._kc_run = _slot_saved["_kc_run"]
    _m.use_keychain = _slot_saved["use_keychain"]
    _m.KC_DEGRADED = ""

sys.exit(0 if ok else 1)
