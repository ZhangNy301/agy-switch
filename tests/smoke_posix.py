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

# Unit checks for fetch_quota() fallback + bucket_cell() rounding
import importlib.machinery, importlib.util
_loader = importlib.machinery.SourceFileLoader("agy_switch_mod", SCRIPT)
_spec = importlib.util.spec_from_loader("agy_switch_mod", _loader)
_m = importlib.util.module_from_spec(_spec)
_loader.exec_module(_m)

# 1. retrieveUserQuotaSummary omits Gemini (e.g. Ultra) -> falls back to retrieveUserQuota
_calls = []
def _fake_post_ultra(token, endpoint, payload=None):
    _calls.append((endpoint, payload))
    if endpoint == "/v1internal:loadCodeAssist":
        return {"paidTier": {"id": "g1-ultra-lite-tier"}, "cloudaicompanionProject": "aicode-consumers"}
    if endpoint == "/v1internal:retrieveUserQuotaSummary":
        return {"groups": [{"displayName": "Claude and GPT models", "buckets": [
            {"window": "5h", "remainingFraction": 1},
            {"window": "weekly", "remainingFraction": 1},
        ]}]}
    if endpoint == "/v1internal:retrieveUserQuota":
        return {"buckets": [
            {"modelId": "gemini-4-hydrogen-sonar", "remainingFraction": 0.96, "resetTime": "2099-01-01T05:00:00Z"},
            {"modelId": "gemini-3-flash", "remainingFraction": 0.98, "resetTime": "2099-01-01T05:00:00Z"},
            {"modelId": "tab_flash_lite_preview", "remainingFraction": 1.0},
        ]}
    raise AssertionError(f"unexpected endpoint {endpoint}")

_orig_post = _m.post
_m.post = _fake_post_ultra
try:
    _q = _m.fetch_quota("fake-token")
finally:
    _m.post = _orig_post
check("fetch_quota fallback fills gemini_5h from retrieveUserQuota",
      _q.get("tier") == "Ultra" and _q.get("gemini_5h") == 0.96
      and _q.get("gemini_5h_reset") == "2099-01-01T05:00:00Z"
      and _q.get("claude_5h") == 1 and _q.get("host") == _m.CLOUDCODE)

# 2. retrieveUserQuotaSummary has both Gemini & Claude -> no extra retrieveUserQuota call
_calls2 = []
def _fake_post_pro(token, endpoint, payload=None):
    _calls2.append(endpoint)
    if endpoint == "/v1internal:loadCodeAssist":
        return {"paidTier": {"id": "g1-pro-tier"}, "cloudaicompanionProject": "aicode-consumers"}
    if endpoint == "/v1internal:retrieveUserQuotaSummary":
        return {"groups": [
            {"displayName": "Gemini Models", "buckets": [{"window": "5h", "remainingFraction": 0.99}]},
            {"displayName": "Claude and GPT models", "buckets": [{"window": "5h", "remainingFraction": 1.0}]},
        ]}
    raise AssertionError(f"should not call {endpoint}")

_m.post = _fake_post_pro
try:
    _q2 = _m.fetch_quota("fake-token")
finally:
    _m.post = _orig_post
check("fetch_quota skips retrieveUserQuota when summary has both",
      _q2.get("gemini_5h") == 0.99 and "/v1internal:retrieveUserQuota" not in _calls2)

# 3. bucket_cell never shows 100% together with a reset countdown
_cell_used = _m.bucket_cell({"gemini_5h": 0.996, "gemini_5h_reset": "2099-01-01T05:00:00Z"}, "gemini_5h")
_cell_full = _m.bucket_cell({"gemini_5h": 1.0, "gemini_5h_reset": "2099-01-01T05:00:00Z"}, "gemini_5h")
check("bucket_cell caps <0.999 at 99% with countdown", "99%" in _cell_used and "↻" in _cell_used)
check("bucket_cell shows 100% without countdown when full", "100%" in _cell_full and "↻" not in _cell_full)

sys.exit(0 if ok else 1)
