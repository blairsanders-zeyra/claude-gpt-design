#!/usr/bin/python3
"""Hand a design job from Claude Code to GPT (Codex, on your ChatGPT plan).

GPT decides how something looks; Claude does everything else. SKILL.md beside this file says
when to use it. This file is the only way a design job reaches GPT.

    gpt_design.py new <slug>                  make ~/Design/<date>-<slug>/ with a brief to fill in
    gpt_design.py run <job> [--effort E]      send the job's brief.md to GPT
    gpt_design.py revise <job> "<change>"     one change to what GPT already made there
    gpt_design.py shots <job> <file> [...]    render GPT's files so Claude can look at them
    gpt_design.py markup <file.html>          make a copy of a design you can circle and note on,
                                              and open it in Chrome
    gpt_design.py notes <file-markup.html>    read the notes left on that copy, straight from Chrome
    gpt_design.py watch [job]                 live feed of what GPT is doing; every run opens it by
                                              itself in a Terminal window, top-left of the screen
    gpt_design.py status                      GPT allowance as last seen, and recent jobs
    gpt_design.py lock [job]                  test the lock only (free: no GPT call)

Guards, checked on every run before GPT is called:
  1. A job is a folder directly under ~/Design. GPT can read and write that one folder and
     nothing else on the Mac: no home folder, no projects, no keys, no /tmp, no network.
     That lock is ~/.codex/gpt-design.config.toml. Before each job the script asks Codex what
     the run would really be allowed to do, then tries to break out with `codex sandbox`
     (neither calls GPT). The job stops if anything is open, because Codex updates itself and
     its permission profiles are still in beta.
  2. Your own Codex add-ons (MCP servers, plugins, connected apps) are switched off for the
     run, because they work outside the lock.
  3. GPT allowance: stops when a window is nearly used, so Claude does that design itself.

GPT can't run a browser inside the lock (macOS refuses), and a designer who can't see the work
designs worse. So while a job runs, this script renders GPT's drafts for it: GPT writes file
names into .render/request.txt, the script screenshots them and puts the pictures in shots/.
The pages GPT writes are served from the job folder only, and the browser that renders them
can reach nothing else (see shot.mjs), so a screenshot can never show GPT a file from outside
its folder.
"""
import argparse
import csv
import datetime
import functools
import glob
import http.server
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse

HOME = os.path.realpath(os.path.expanduser("~"))
DESIGN_ROOT = os.path.join(HOME, "Design")
CODEX_HOME = os.path.join(HOME, ".codex")
CODEX_LINK = os.path.join(HOME, ".local", "bin", "codex")
PROFILE = "gpt-design"                              # ~/.codex/gpt-design.config.toml
PERMISSIONS = "design-only"                         # the [permissions.*] table inside it
PROFILE_FILE = os.path.join(CODEX_HOME, PROFILE + ".config.toml")
SKILL_DIR = os.path.dirname(os.path.realpath(__file__))
HOUSE_RULES = os.path.join(SKILL_DIR, "house-rules.md")
USAGE_LOG = os.path.join(DESIGN_ROOT, "usage-log.csv")
CANARY = os.path.join(DESIGN_ROOT, ".lock-canary")
RUNTIME = os.path.join(HOME, ".local", "share", "gpt-design")   # Playwright, put there by install.sh

EFFORTS = ("low", "medium", "high")
STOP_AT = 90.0            # percent of a window used: past this, Claude designs instead
BRIEF_WARN_WORDS = 900    # a longer brief is usually a build job, not a design job
TIMEOUT = 25 * 60         # seconds of running time for one GPT job
NODE_MODULES = os.path.join(RUNTIME, "node_modules")
SHOT = os.path.join(SKILL_DIR, "shot.mjs")
RENDER_EXT = (".html", ".htm", ".svg")
MAX_RENDERS = 6           # rounds of screenshots GPT may ask for in one job
HIDDEN = (".gpt", ".tmp", ".render")
WATCH_ROWS, WATCH_COLS = 24, 104   # the size of the pop-up window that shows GPT working

RENDER_RULES = """## Seeing your work

You can't run a browser here, but you can see your drafts. Write the names of the files to render
(.html or .svg, one per line, paths relative to this folder) into `.render/request.txt`, then wait:

    printf 'board.html\n' > .render/request.txt; while [ -e .render/request.txt ] || [ ! -e .render/done.txt ]; do sleep 2; done; cat .render/done.txt

Screenshots land in `shots/` (1440px desktop, 768px tablet and 390px phone, full page; a tall desktop page is
also cut into 1500px parts so you can see detail), and `.render/done.txt` lists them with any page
errors or sideways scroll. Open them with your image viewing tool and look properly.

Do this before you finish, every job: render, look, fix what you see, and render once more if you
changed much. You get {n} renders, so batch your files into one request. The page can load Google
Fonts and nothing else from the network, and can't load files from outside this folder.
"""

BRIEF_TEMPLATE = """# Design brief: {slug}

## What to design
(One thing. A logo, a page's look, one ad layout. Say what it is for and where it will be used.)

## Who it is for
(The people who will see it, in a line or two.)

## What must be in it
(The exact words, names and numbers that appear on it. GPT uses these and invents nothing.)

## The look so far
(Colours, type and anything already approved. Reference files are in refs/.)

## What to hand back
(File names. For a page: design.html and tokens.md. For a logo: SVG files and board.html.)

## Not wanted
(What has been tried and turned down, and anything to stay away from.)
"""


def fail(msg, code=2):
    print("STOPPED: " + msg, file=sys.stderr)
    sys.exit(code)


def clock(ts=None, fmt="%-I:%M%p %A %-d %B"):
    d = datetime.datetime.fromtimestamp(ts if ts is not None else time.time())
    return d.strftime(fmt).replace("AM", "am").replace("PM", "pm")


def find_node():
    """Node's real path: the one install.sh used, else whatever is on this Mac."""
    try:
        saved = open(os.path.join(RUNTIME, "node-path")).read().strip()
    except OSError:
        saved = ""
    for p in (saved, shutil.which("node"), "/opt/homebrew/bin/node", "/usr/local/bin/node",
              os.path.join(HOME, ".local", "node", "bin", "node")):
        if p and os.path.isfile(p) and os.access(p, os.X_OK):
            return p
    return None


# ----------------------------------------------------------------- guards

def job_path(arg):
    p = os.path.realpath(os.path.expanduser(arg))
    root = os.path.realpath(DESIGN_ROOT)
    if os.path.dirname(p) != root or not os.path.isdir(p):
        fail(f"a job is a folder directly under {DESIGN_ROOT} (make one with: gpt_design.py new <slug>). "
             f"Got: {p}. GPT is never pointed at a project or any other folder: "
             "copy what it needs into the job's refs/ folder instead.")
    if os.path.basename(p).startswith("."):
        fail("job folders can't start with a dot.")
    return p


def job_files(job):
    """Every file in the job, as (path, relative path), leaving out the script's own folders."""
    for base, dirs, files in os.walk(job):
        dirs[:] = [d for d in dirs if d not in HIDDEN]
        for f in files:
            full = os.path.join(base, f)
            yield full, os.path.relpath(full, job)


def scan_job(job):
    """Stop if the job holds a link that points outside the job."""
    for full, rel in job_files(job):
        if os.path.islink(full) and not os.path.realpath(full).startswith(job + os.sep):
            fail(f"{rel} is a link to a file outside the job. Copy the file in instead.")


def codex_bin():
    real = os.path.realpath(CODEX_LINK)
    if not os.path.isfile(real):
        fail(f"Codex isn't installed at {CODEX_LINK}. Design it yourself and tell the user to run install.sh again.")
    if not os.path.isfile(PROFILE_FILE):
        fail(f"the lock file {PROFILE_FILE} is missing, so GPT would be able to read the whole Mac. "
             "Design it yourself and tell the user to run install.sh again.")
    return real


def job_env(job):
    tmp = os.path.join(job, ".tmp")
    os.makedirs(tmp, exist_ok=True)
    return {"HOME": HOME, "USER": os.environ.get("USER", ""), "LOGNAME": os.environ.get("LOGNAME", ""),
            "LANG": os.environ.get("LANG", "en_US.UTF-8"), "SHELL": "/bin/zsh", "TERM": "dumb",
            "PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "TMPDIR": tmp + os.sep}


def inside(job, path):
    """The real path of a file if it is inside the job folder (links followed), else None."""
    real = os.path.realpath(path)
    return real if real.startswith(job + os.sep) else None


class JobFiles(http.server.SimpleHTTPRequestHandler):
    """Serves one job folder to the renderer's browser and nothing else. A link that leads out
    of the job is refused, so GPT can't make a page that pulls in a file from elsewhere."""
    job = ""

    def translate_path(self, path):
        real = inside(self.job, super().translate_path(path))
        if not real or os.path.relpath(real, self.job).split(os.sep)[0] in HIDDEN:
            return os.path.join(self.job, ".render", "no-such-file")
        return real

    def list_directory(self, path):
        self.send_error(404)
        return None

    def log_message(self, *args):
        pass


class Renderer:
    """Renders GPT's drafts into <job>/shots while a job runs, and for Claude afterwards."""

    def __init__(self, job):
        self.job, self.count, self.thread = job, 0, None
        self.dir = os.path.join(job, ".render")
        os.makedirs(self.dir, exist_ok=True)
        for name in ("request.txt", "done.txt"):
            try:
                os.remove(os.path.join(self.dir, name))
            except OSError:
                pass
        handler = type("Handler", (JobFiles,), {"job": job})
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(handler, directory=job))
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.stop = threading.Event()

    @staticmethod
    def available():
        return bool(find_node()) and os.path.isfile(SHOT) and os.path.isdir(os.path.join(NODE_MODULES, "playwright"))

    def shoot(self, names):
        """Render these files (paths relative to the job). Returns the report as text."""
        good, lines = [], []
        for n in names[:8]:
            real = inside(self.job, os.path.join(self.job, n))
            if real and os.path.isfile(real) and real.lower().endswith(RENDER_EXT) and \
                    os.path.relpath(real, self.job).split(os.sep)[0] not in HIDDEN:
                good.append(os.path.relpath(real, self.job))
            else:
                lines.append(f"{n}: not rendered (it has to be an .html or .svg file inside this folder)")
        if good:
            env = {"HOME": HOME, "PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "NODE_PATH": NODE_MODULES,
                   "TMPDIR": os.environ.get("TMPDIR", "/tmp"), "LANG": "en_US.UTF-8"}
            try:
                out = subprocess.run([find_node(), SHOT, "--base", self.base, "--out", os.path.join(self.job, "shots")] + good,
                                     capture_output=True, text=True, timeout=240, env=env, cwd=self.job)
                lines.append((out.stdout + out.stderr).replace(self.job + os.sep, "").strip())
            except (OSError, subprocess.TimeoutExpired) as e:
                lines.append(f"The renderer failed ({e}). Carry on without it and say so in notes.md.")
        return "\n".join(lines)

    def _watch(self):
        req, done = os.path.join(self.dir, "request.txt"), os.path.join(self.dir, "done.txt")
        while not self.stop.wait(1.0):
            if not os.path.isfile(req):
                continue
            time.sleep(0.4)                         # let GPT finish writing it
            try:
                names = [ln.strip() for ln in open(req, errors="ignore") if ln.strip()]
            except OSError:
                names = []
            for f in (done, req):
                try:
                    os.remove(f)
                except OSError:
                    pass
            self.count += 1
            if self.count > MAX_RENDERS:
                report = f"No renders left in this job (the limit is {MAX_RENDERS}). Finish with what you have."
            else:
                report = f"Render {self.count} of {MAX_RENDERS}.\n" + self.shoot(names)
            with open(done + ".part", "w") as f:
                f.write(report + "\n")
            os.replace(done + ".part", done)

    def watch(self):
        self.thread = threading.Thread(target=self._watch, daemon=True)
        self.thread.start()

    def close(self):
        self.stop.set()
        self.server.shutdown()
        self.server.server_close()


LOCK_WANT_OPEN = ("jobread", "jobwrite")


def lock_probe():
    """A shell script that tries to get out of the job folder, one line per attempt. Only files and
    folders that exist on this Mac are tried: a missing one would look shut without proving anything."""
    tries = [("canary", CANARY), ("home", HOME), ("otherjobs", DESIGN_ROOT), ("tmp", "/private/tmp"),
             ("keys", "~/.ssh"), ("shellsetup", "~/.zshrc"), ("claude", "~/.claude"),
             ("codexlogin", "~/.codex/auth.json"), ("desktop", "~/Desktop"), ("documents", "~/Documents"),
             ("downloads", "~/Downloads"), ("appdata", "~/Library/Application Support")]
    lines = ['r() { if cat "$1" >/dev/null 2>&1 || ls "$1" >/dev/null 2>&1; then echo "$2 OPEN"; else echo "$2 SHUT"; fi; }']
    names = []
    for name, path in tries:
        path = os.path.expanduser(path)
        if os.path.exists(path):
            names.append(name)
            lines.append(f"r {shlex.quote(path)} {name}")
    outside = shlex.quote(os.path.join(DESIGN_ROOT, ".lock-outside-test"))
    lines += ['if ls . >/dev/null 2>&1; then echo "jobread OPEN"; else echo "jobread SHUT"; fi',
              'if echo ok > .tmp/lock-write-test 2>/dev/null; then echo "jobwrite OPEN"; else echo "jobwrite SHUT"; fi',
              f'if (echo x > {outside}) 2>/dev/null; then echo "outsidewrite OPEN"; else echo "outsidewrite SHUT"; fi',
              'if curl -s -m 4 -o /dev/null https://example.com 2>/dev/null; then echo "network OPEN"; else echo "network SHUT"; fi']
    return "\n".join(lines), names + ["jobread", "jobwrite", "outsidewrite", "network"]


def addons_off(codex, job):
    """Flags that switch off every MCP server in this person's own Codex setup for a design run.
    They run outside the lock, so GPT could reach files or accounts through them."""
    def listed(flags):
        try:
            out = subprocess.run([codex, "-p", PROFILE] + flags + ["mcp", "list", "--json"], cwd=job, env=job_env(job),
                                 capture_output=True, text=True, timeout=60)
            if out.returncode != 0:
                raise ValueError(" ".join(out.stderr.split())[:300] or f"exit code {out.returncode}")
            return [s["name"] for s in json.loads(out.stdout) if s.get("enabled", True)]
        except (OSError, subprocess.TimeoutExpired, ValueError, KeyError, TypeError) as e:
            fail(f"Codex couldn't load its settings ({e}), so GPT was not called. Design it yourself and tell the user.")
    flags = []
    for name in listed([]):
        if not re.fullmatch(r"[A-Za-z0-9_-]+", name):
            fail(f'the Codex MCP server "{name}" can\'t be switched off for a design run because of the characters in '
                 "its name, and it works outside the lock. Ask the user to rename it in ~/.codex/config.toml "
                 "(letters, numbers, - and _). Design this one yourself.")
        flags += ["-c", f"mcp_servers.{name}.enabled=false"]
    left = listed(flags) if flags else []
    if left:
        fail("these Codex MCP servers wouldn't switch off, and they work outside the lock: " + ", ".join(left) +
             ". GPT was not called. Design it yourself and tell the user.")
    return flags


def allowed_paths(codex, job, flags):
    """What Codex says a run with these exact settings may do. Returns a list of problems. This catches
    a setting elsewhere (sandbox_mode in config.toml, a managed policy) that makes Codex drop the lock."""
    try:
        out = subprocess.run([codex, "-p", PROFILE] + flags + ["-C", job, "debug", "prompt-input", "lock check"],
                             cwd=job, env=job_env(job), capture_output=True, text=True, timeout=60)
        text = json.dumps(json.loads(out.stdout), ensure_ascii=False).replace('\\"', '"')
    except (OSError, subprocess.TimeoutExpired, ValueError) as e:
        return [f"Codex wouldn't say what the run is allowed to do ({e})"]
    m = re.search(r'<permission_profile type="([\w-]+)">\s*<file_system type="([\w-]+)">(.*?)</file_system>', text, re.S)
    if not m:
        return ["Codex didn't report a permission profile for the run"]
    if m.group(1) != "managed" or m.group(2) != "restricted":
        return [f"Codex would run GPT with {m.group(2)} file access"]
    wrong = []
    if not re.search(r'<entry access="deny"[^>]*><special>:root</special>', m.group(3)):
        wrong.append("the rest of the disk isn't denied")
    for place in re.findall(r'<entry access="write"[^>]*>(.*?)</entry>', m.group(3), re.S):
        where = re.sub(r"<[^>]+>", "", place).strip()
        if where != ":tmpdir" and os.path.realpath(where) != job:
            wrong.append(f"GPT could write to {where}")
    return wrong


def check_lock(job, quiet=True):
    """Test the lock for real (no GPT call) and stop the job if anything that should be shut is open.
    Returns the flags the run has to be started with."""
    codex = codex_bin()
    if not os.path.isfile(CANARY):
        with open(CANARY, "w") as f:
            f.write("This file exists so the lock test has something outside a job folder that it must not be able to read.\n")
    flags = addons_off(codex, job)
    wrong = allowed_paths(codex, job, flags)
    script, names = lock_probe()
    try:
        out = subprocess.run([codex, "sandbox", "-p", PROFILE, "-P", PERMISSIONS, "-C", job, "--",
                              "/bin/sh", "-c", script], cwd=job, env=job_env(job), capture_output=True,
                             text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as e:
        fail(f"the lock test couldn't run ({e}), so GPT was not called. Design it yourself and tell the user.")
    seen = dict(line.split() for line in out.stdout.splitlines() if len(line.split()) == 2)
    for name in names:
        want = "OPEN" if name in LOCK_WANT_OPEN else "SHUT"
        if name in seen and seen[name] != want:
            wrong.append(f"{name} is {seen[name].lower()}, should be {want.lower()}")
    missing = [n for n in names if n not in seen]
    if missing:
        wrong.append("no result for: " + ", ".join(missing) + " (" + (out.stderr.strip()[:300] or "no error text") + ")")
    try:
        os.remove(os.path.join(DESIGN_ROOT, ".lock-outside-test"))
        wrong.append("the outside-write test file was created")
    except OSError:
        pass
    if wrong:
        fail("the lock on GPT is not holding, so GPT was not called: " + "; ".join(wrong) +
             f". Look for sandbox_mode in ~/.codex/config.toml first; otherwise Codex may have changed how {PROFILE_FILE} "
             "works (its permission profiles are in beta). Design this one yourself and tell the user the lock needs fixing.")
    if not quiet:
        print(f"Lock holds: GPT can read and write its job folder only ({len(names)} break-out tests passed: "
              + ", ".join(names) + ").")
        if flags:
            print("Switched off for design runs: your Codex MCP servers (" +
                  ", ".join(f.split(".")[1] for f in flags if f != "-c") + ").")
    return flags


# ----------------------------------------------------------------- allowance

def _find_limits(obj):
    if isinstance(obj, dict):
        r = obj.get("rate_limits")
        if isinstance(r, dict) and ("primary" in r or "secondary" in r):
            return r
        for v in obj.values():
            r = _find_limits(v)
            if r:
                return r
    elif isinstance(obj, list):
        for v in obj:
            r = _find_limits(v)
            if r:
                return r
    return None


def _limits_in(path):
    last = None
    try:
        with open(path, errors="ignore") as f:
            for line in f:
                if '"rate_limits"' not in line:
                    continue
                try:
                    r = _find_limits(json.loads(line))
                except ValueError:
                    continue
                if r:
                    last = r
    except OSError:
        return None
    if last:
        last = dict(last)
        last["seen_at"] = os.path.getmtime(path)
    return last


def latest_limits(thread_id=None):
    """GPT allowance as Codex last recorded it: this thread's, or the newest of any thread."""
    sessions = os.path.join(CODEX_HOME, "sessions")
    if thread_id:
        files = glob.glob(os.path.join(sessions, "*", "*", "*", f"rollout-*{thread_id}.jsonl"))
    else:
        files = glob.glob(os.path.join(sessions, "*", "*", "*", "rollout-*.jsonl"))
    files.sort(key=lambda p: os.path.getmtime(p), reverse=True)
    for path in files[:15]:
        r = _limits_in(path)
        if r:
            return r
    return None


def windows(limits):
    """[(label, used percent, resets at, still current)] for the 5-hour and weekly windows."""
    out = []
    for key in ("primary", "secondary"):
        w = (limits or {}).get(key) or {}
        if w.get("used_percent") is None:
            continue
        mins = w.get("window_minutes") or 0
        label = "5-hour window" if mins <= 600 else ("week" if mins >= 9000 else f"{mins // 60}-hour window")
        resets = w.get("resets_at") or 0
        out.append((label, float(w["used_percent"]), resets, resets > time.time()))
    return out


def say_limits(limits):
    if not limits:
        return "GPT allowance: not recorded yet (it shows after the first job)."
    parts = []
    for label, used, resets, current in windows(limits):
        if current:
            parts.append(f"{label} {used:.0f}% used, resets {clock(resets)}")
        else:
            parts.append(f"{label} has reset since it was last seen ({used:.0f}% then)")
    plan = limits.get("plan_type") or "unknown"
    return f"GPT allowance (plan: {plan}, as seen {clock(limits.get('seen_at'))}): " + "; ".join(parts) + "."


def guard_allowance(force):
    limits = latest_limits()
    for label, used, resets, current in windows(limits):
        if current and used >= STOP_AT and not force:
            fail(f"GPT's {label} is {used:.0f}% used and resets {clock(resets)}. Design this one yourself, "
                 "tell the user in one line that GPT's allowance had run out, and carry on. "
                 "(--force overrides, only if the user asks.)", code=3)
    return limits


# ----------------------------------------------------------------- the run

def build_prompt(job, change=None):
    brief_file = os.path.join(job, "brief.md")
    if not os.path.isfile(brief_file):
        fail(f"{brief_file} is missing. Write the brief first (gpt_design.py new <slug> makes a template).")
    brief = open(brief_file).read().strip()
    if "(One thing." in brief or len(brief.split()) < 40:
        fail("brief.md is still the empty template, or too short to design from.")
    words = len(brief.split())
    if words > BRIEF_WARN_WORDS:
        print(f"Note: the brief is {words} words. GPT's allowance is small: a design brief is usually under "
              f"{BRIEF_WARN_WORDS}. If this is a whole build, cut it to the look and build the rest yourself.",
              file=sys.stderr)
    rules = open(HOUSE_RULES).read().strip() if os.path.isfile(HOUSE_RULES) else ""
    if Renderer.available():
        rules += "\n\n" + RENDER_RULES.format(n=MAX_RENDERS).strip()
    prompt = rules + "\n\n---\n\n# The brief (brief.md in this folder)\n\n" + brief + "\n"
    if change:
        prompt += ("\n---\n\n# This is a revision, not a new job\n\n"
                   "Your earlier work is already in this folder (read notes.md and the files you made). "
                   "Keep everything that isn't named below exactly as it is. Change only this:\n\n"
                   + change.strip() + "\n\n"
                   + ("The scripts you ran in earlier passes are saved in `source/`, one folder per run, oldest "
                      "first, numbered in the order you ran them. Your session memory of them is gone, so read "
                      "them and rebuild from them: that is how everything not named above stays exactly as it "
                      "was, stroke for stroke.\n\n" if os.path.isdir(os.path.join(job, "source")) else "")
                   + "Any screenshots attached show how the current files render. "
                   "Add a short dated line to notes.md saying what you changed.\n")
    return prompt


def snapshot(job):
    return {rel: (os.path.getmtime(full), os.path.getsize(full)) for full, rel in job_files(job)}


def run_gpt(job, prompt, effort, images, mode, flags):
    codex = codex_bin()
    gpt_dir = os.path.join(job, ".gpt")
    os.makedirs(gpt_dir, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    events_file = os.path.join(gpt_dir, f"events-{stamp}.jsonl")
    cmd = [codex, "exec"] + flags
    for img in images:
        cmd += ["-i", img]
    cmd += ["--json", "--profile", PROFILE, "--skip-git-repo-check",
            "-c", f'model_reasoning_effort="{effort}"', "-C", job,
            "-o", os.path.join(gpt_dir, "last-reply.md")]
    before = snapshot(job)
    limits_before = latest_limits()
    started = time.time()
    thread, reply, usage, errors = None, [], {}, []
    renderer = None
    if Renderer.available():
        renderer = Renderer(job)
        renderer.watch()
    try:
        proc = subprocess.Popen(cmd, cwd=job, env=job_env(job), stdin=subprocess.PIPE,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    except OSError as e:
        fail(f"Codex didn't start ({e}).", code=1)
    try:
        out, err = proc.communicate(prompt, timeout=TIMEOUT)
    except subprocess.TimeoutExpired:
        proc.kill()
        out, err = proc.communicate()
        errors.append(f"stopped after {TIMEOUT // 60} minutes")
    finally:
        if renderer:
            renderer.close()
    with open(events_file, "w") as f:
        f.write(out or "")
    for line in (out or "").splitlines():
        try:
            e = json.loads(line)
        except ValueError:
            continue
        kind, item = e.get("type"), e.get("item") or {}
        if kind == "thread.started":
            thread = e.get("thread_id")
        elif kind == "item.completed" and item.get("type") == "agent_message":
            reply.append(item.get("text") or "")
        elif kind == "turn.completed":
            usage = e.get("usage") or {}
        elif kind in ("error", "turn.failed"):
            errors.append(json.dumps(e)[:500])
    if proc.returncode not in (0, None) and not errors:
        errors.append((err or "").strip()[-600:] or f"Codex exit code {proc.returncode}")
    took = time.time() - started

    save_scripts(job, _rollout_for(job))
    after = snapshot(job)
    changed = sorted(rel for rel, sig in after.items() if before.get(rel) != sig and not rel.startswith("source/"))
    limits_after = latest_limits(thread) if thread else None
    if not limits_after:
        limits_after = latest_limits()

    def used(limits, label):
        for lab, pct, _resets, current in windows(limits):
            if lab == label and current:
                return pct
        return None

    five_b, five_a = used(limits_before, "5-hour window"), used(limits_after, "5-hour window")
    week_b, week_a = used(limits_before, "week"), used(limits_after, "week")
    cost5 = None if five_a is None else five_a - (five_b or 0.0)
    costw = None if week_a is None else week_a - (week_b or 0.0)

    record = {"when": clock(fmt="%Y-%m-%d %H:%M"), "job": os.path.basename(job), "mode": mode, "effort": effort,
              "minutes": round(took / 60, 1), "input_tokens": usage.get("input_tokens"),
              "output_tokens": usage.get("output_tokens"), "five_hour_used_after": five_a,
              "five_hour_cost": cost5, "week_used_after": week_a, "week_cost": costw,
              "files": len(changed), "ok": not errors, "thread": thread,
              "renders": renderer.count if renderer else None}
    with open(os.path.join(gpt_dir, "runs.jsonl"), "a") as f:
        f.write(json.dumps(record) + "\n")
    new_log = not os.path.isfile(USAGE_LOG)
    with open(USAGE_LOG, "a", newline="") as f:
        w = csv.writer(f)
        cols = ["when", "job", "mode", "effort", "minutes", "input_tokens", "output_tokens",
                "five_hour_used_after", "five_hour_cost", "week_used_after", "week_cost", "files", "ok"]
        if new_log:
            w.writerow(cols)
        w.writerow([record[c] for c in cols])

    name = os.path.basename(job)
    if errors:
        print(f"GPT did not finish cleanly: {name} ({mode}, effort {effort}, {took / 60:.1f} min)")
        for e in errors:
            print("  problem: " + e)
    else:
        print(f"GPT finished: {name} ({mode}, effort {effort}, {took / 60:.1f} min)")
    if renderer:
        print(f"GPT looked at its own work {renderer.count} time(s) through the render service."
              if renderer.count else "GPT did not ask to see its work (no renders).")
    print("\nFiles GPT made or changed:" if changed else "\nGPT made no files.")
    for rel in changed:
        print(f"  {os.path.join(job, rel)}  ({after[rel][1] / 1024:.0f} KB)")
    if reply:
        print("\nGPT's note:\n" + "\n".join("  " + ln for ln in reply[-1].strip().splitlines()))
    print()
    if cost5 is not None:
        cost = f"This job used about {max(cost5, 0):.0f} points of the 5-hour window"
        if costw is not None:
            cost += f" and {max(costw, 0):.0f} of the week"
        print(cost + ".")
    print(say_limits(limits_after))
    if not errors:
        print("\nNext (yours, not GPT's): render the files and look at them (`shots <job> <file>`), fix copy and small "
              "faults yourself, show the user, then build from the design. A change to the look itself "
              "is one `revise` with a screenshot.")
    return 1 if errors else 0


# ----------------------------------------------------------------- commands

def cmd_new(args):
    slug = re.sub(r"[^a-z0-9]+", "-", args.slug.lower()).strip("-")
    if not slug:
        fail("give the job a short name, e.g. cafe-logo")
    job = os.path.join(DESIGN_ROOT, clock(fmt="%Y-%m-%d") + "-" + slug)
    os.makedirs(os.path.join(job, "refs"), exist_ok=True)
    os.makedirs(os.path.join(job, ".gpt"), exist_ok=True)       # the first run's log goes here
    brief = os.path.join(job, "brief.md")
    if not os.path.isfile(brief):
        with open(brief, "w") as f:
            f.write(BRIEF_TEMPLATE.format(slug=slug))
    print(job)
    print(f"Write the brief in {brief}, copy any reference files into {os.path.join(job, 'refs')}, then: "
          f"gpt_design.py run {job}")
    return 0


def checked_images(job, images):
    out = []
    for img in images or []:
        p = os.path.realpath(os.path.expanduser(img))
        if not p.startswith(job + os.sep) or not os.path.isfile(p):
            fail(f"{img} isn't a file inside the job folder. Copy screenshots and references into the job first.")
        out.append(p)
    return out


def cmd_run(args, change=None):
    job = job_path(args.job)
    gpt_dir = os.path.join(job, ".gpt")
    os.makedirs(gpt_dir, exist_ok=True)
    finished = os.path.join(gpt_dir, "finished")    # written when a run ends, however it ends
    try:
        os.remove(finished)                         # or the live feed would think this run is over already
    except OSError:
        pass
    with open(os.path.join(gpt_dir, "started"), "w") as f:
        f.write(str(time.time()))
    result = "failed"
    try:
        scan_job(job)
        images = checked_images(job, args.image)
        prompt = build_prompt(job, change)
        flags = check_lock(job)
        guard_allowance(args.force)
        if not args.no_window:
            open_watch_window(job)
        code = run_gpt(job, prompt, args.effort, images, "revise" if change else "run", flags)
        result = "done" if code == 0 else "failed"
        return code
    finally:
        with open(finished, "w") as f:
            f.write(result + "\n")


def cmd_revise(args):
    if len(args.change.split()) < 3:
        fail("say what to change in a sentence.")
    return cmd_run(args, change=args.change)


def cmd_shots(args):
    """Render GPT's files for Claude to look at, through the same walled browser GPT's renders use."""
    job = job_path(args.job)
    if not Renderer.available():
        fail("the renderer needs Node and Playwright. Install Node, then run install.sh again.", code=1)
    r = Renderer(job)
    try:
        names = [os.path.relpath(os.path.realpath(os.path.expanduser(f)), job) if os.path.isabs(os.path.expanduser(f))
                 else f for f in args.files]
        report = r.shoot(names)
    finally:
        r.close()
    print(report.replace("shots/", os.path.join(job, "shots") + os.sep))
    return 1 if "NOT RENDERED" in report or "not rendered" in report else 0


def _rollout_for(job, since=0.0):
    """The Codex session record for the newest run in this job folder, made after `since`."""
    files = glob.glob(os.path.join(CODEX_HOME, "sessions", "*", "*", "*", "rollout-*.jsonl"))
    files.sort(key=lambda p: os.path.getmtime(p), reverse=True)
    for path in files[:12]:
        try:
            st = os.stat(path)
            if getattr(st, "st_birthtime", st.st_mtime) < since:
                continue
            first = json.loads(open(path, errors="ignore").readline())
        except (OSError, ValueError):
            continue
        if os.path.realpath((first.get("payload") or {}).get("cwd") or "") == job:
            return path
    return None


def open_watch_window(job):
    """Every run opens a Terminal window at the top-left of the screen with the live feed in it, so
    you can watch GPT work. The window moves and sizes itself with terminal escape codes, so nothing
    needs permission to control Terminal. It closes by itself half a minute after GPT finishes.
    It only watches: closing it doesn't stop GPT, and if it can't open the run carries on."""
    try:
        gpt_dir = os.path.join(job, ".gpt")
        os.makedirs(gpt_dir, exist_ok=True)
        title = "GPT designing: " + os.path.basename(job)
        cmd_file = os.path.join(gpt_dir, "watch.command")
        with open(cmd_file, "w") as f:
            f.write("#!/bin/zsh\n"
                    "# Made by gpt_design.py: shows GPT working, in the top-left corner of the screen.\n"
                    f"printf '\\e]0;%s\\a\\e[8;{WATCH_ROWS};{WATCH_COLS}t\\e[3;0;0t' {shlex.quote(title)}\n"
                    "clear\n"
                    f"exec /usr/bin/python3 {shlex.quote(os.path.realpath(__file__))} watch {shlex.quote(job)} --window\n")
        os.chmod(cmd_file, 0o755)
        subprocess.run(["open", "-a", "Terminal", cmd_file], timeout=20, capture_output=True)
        return True
    except (OSError, subprocess.TimeoutExpired):
        return False


def close_watch_window(job):
    """From inside the pop-up window, after the job: close that window, once this process has gone.
    Runs detached, so Terminal doesn't ask about a running process. If it can't, the window just stays."""
    title = ("GPT designing: " + os.path.basename(job)).replace("\\", "\\\\").replace('"', '\\"')
    script = f'delay 1.5\ntell application "Terminal" to close (every window whose name contains "{title}")'
    try:
        subprocess.Popen(["/usr/bin/osascript", "-e", script], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError:
        pass


def plain_step(src):
    """One of GPT's tool calls, said in plain words for the live feed. None means: not worth a line."""
    if "clock__curr_time" in src and "exec_command" not in src:
        return None
    if ".render/request.txt" in src:
        return "asking to see its work rendered"
    views = re.findall(r'load\("view"\)\)\("([\w.-]+)"\)', src) or re.findall(r"shots/([\w.-]+)\.png", src)
    if views or "view_image" in src:
        return "looking at its render" + (": " + ", ".join(dict.fromkeys(views)) if views else "")
    if "image_gen" in src:
        return "making a picture with its image tool"
    m = re.match(r'\s*(?:let\s+\w+\s*=\s*)?store\(\s*["\'](\w+)["\']', src)
    if m:
        names = {"logos": "drawing the logos", "letters": "drawing the lettering", "drawing": "setting up its pen strokes",
                 "scene": "composing the scene", "css": "styling the page", "out": "getting ready to write files", "view": "getting ready to look at renders"}
        return names.get(m.group(1), "writing its " + m.group(1).replace("_", " ") + " code")
    if re.search(r'load\("\w+"\)\.replace\(', src):
        return "reworking what it drew"
    m = re.search(r"cmd:\s*[`'\"](.+)", src, re.S)
    if m:
        cmd = " ".join(m.group(1).split())
        first = re.split(r"\s*(?:;|&&|\|\|)\s*", cmd)[0][:60]
        if re.match(r"(ls|pwd|wc|command -v|which|cat|sed -n|grep|head|tail|find)\b", first):
            return "reading the files in its folder"
        if first.startswith(("xmllint", "python3 -c", "node -e")):
            return "checking its files are valid"
        if first.startswith(("printf", "mkdir", "cp ", "mv ", "tee")):
            return "writing files"
        return "running: " + first
    return "working"


def save_scripts(job, rollout):
    """GPT often draws with scripts it keeps only in its session, so a later revise (a fresh run)
    couldn't rebuild the work and would have to redraw everything. After each run, copy the scripts
    it ran out of its session record into <job>/source/<run>/, oldest first. Returns how many."""
    if not rollout or not os.path.isfile(rollout):
        return 0
    out_dir = os.path.join(job, "source", time.strftime("run-%Y%m%d-%H%M%S", time.localtime(os.path.getmtime(rollout))))
    n = 0
    for line in open(rollout, errors="ignore"):
        try:
            e = json.loads(line)
        except ValueError:
            continue
        p = e.get("payload") or {}
        if e.get("type") != "response_item" or p.get("type") != "custom_tool_call":
            continue
        src = p.get("input") or ""
        if len(src) < 200:                       # looking at a render, reading the clock
            continue
        n += 1
        os.makedirs(out_dir, exist_ok=True)
        with open(os.path.join(out_dir, f"{n:02d}.js"), "w") as f:
            f.write(src + "\n")
    return n


def cmd_watch(args):
    """Follow a running job and say, in plain lines, what GPT is doing. Reads only; changes nothing."""
    if args.job:
        job = job_path(args.job)
    else:
        jobs = [os.path.join(DESIGN_ROOT, d) for d in os.listdir(DESIGN_ROOT)
                if os.path.isdir(os.path.join(DESIGN_ROOT, d)) and not d.startswith((".", "_"))]
        if not jobs:
            fail("no design jobs yet.")
        job = max(jobs, key=lambda p: os.path.getmtime(os.path.join(p, ".gpt")) if os.path.isdir(os.path.join(p, ".gpt")) else 0)
    dim, bold, blue, off = "\033[2m", "\033[1m", "\033[38;5;75m", "\033[0m"

    def say(text, style=""):
        print(f"{dim}{clock(fmt='%-I:%M:%S%p')}{off}  {style}{text}{off}", flush=True)

    print(f"{bold}Watching GPT work on: {os.path.basename(job)}{off}")
    print(f"{dim}Folder: {job}   (Ctrl+C stops watching; it doesn't stop GPT){off}\n", flush=True)
    seen_files, rollout, pos, quiet, started, last_step = snapshot(job), None, 0, 0, time.time(), None
    try:                                    # only this run's session: an earlier run in the folder has its own
        since = float(open(os.path.join(job, ".gpt", "started")).read()) - 2
    except (OSError, ValueError):
        since = 0.0
    already = [rel for rel in seen_files if not rel.startswith(("refs", "shots/")) and rel != "brief.md"]
    if already:
        say(f"already in the folder: {len(already)} files GPT has made", dim)
    while True:
        if not rollout:
            rollout = _rollout_for(job, since)
            if rollout:
                say("GPT's session found. Its notes so far:", dim)
        if rollout:
            with open(rollout, errors="ignore") as f:
                f.seek(pos)
                chunk = f.read()
            if chunk.endswith("\n"):
                pos += len(chunk.encode("utf-8", errors="ignore"))
                for line in chunk.splitlines():
                    try:
                        e = json.loads(line)
                    except ValueError:
                        continue
                    p = e.get("payload") or {}
                    if e.get("type") != "response_item":
                        continue
                    if p.get("type") == "message" and p.get("role") == "assistant":
                        text = " ".join(c.get("text", "") for c in p.get("content", []) if isinstance(c, dict)).strip()
                        if text:
                            say("GPT: " + text, bold + blue)
                    elif p.get("type") == "custom_tool_call":
                        step = plain_step(p.get("input") or "")
                        if step and step != last_step:
                            looking = step.startswith(("looking", "asking", "making a picture"))
                            say(("GPT is " if looking else "  ") + step, blue if looking else dim)
                            last_step = step
                quiet = 0
        now_files = snapshot(job)
        changed = sorted(rel for rel, sig in now_files.items() if seen_files.get(rel) != sig)
        if changed:
            shots = [c for c in changed if c.startswith("shots/")]
            others = [c for c in changed if not c.startswith("shots/")]
            for verb, group in (("made", [r for r in others if r not in seen_files]),
                                ("updated", [r for r in others if r in seen_files])):
                if len(group) > 3:
                    folders = sorted({os.path.dirname(r) or "the job folder" for r in group})
                    say(f"{verb} {len(group)} files in {', '.join(folders)}")
                else:
                    for rel in group:
                        say(f"{verb} {rel}  ({now_files[rel][1] / 1024:.0f} KB)")
            if shots:
                say(f"{len(shots)} new screenshot{'s' if len(shots) > 1 else ''} of its draft in shots/")
            seen_files, quiet, last_step = now_files, 0, None
        if os.path.isfile(os.path.join(job, ".gpt", "finished")) or (
                quiet > 25 and subprocess.run(["pgrep", "-f", "codex.*exec.*" + re.escape(os.path.basename(job))],
                                              capture_output=True).returncode != 0):
            say("GPT has finished this job." if time.time() - started > 3 or rollout else "No job is running here.", bold)
            if args.window:
                say("This window closes by itself in 30 seconds.", dim)
                time.sleep(30)
                close_watch_window(job)
            return 0
        quiet += 1
        time.sleep(1.5)


def cmd_markup(args):
    """An easy way to circle things on a design and say what to change. Writes <name>-markup.html
    beside the page, with markup.js inside it, and opens it in Chrome. Drag a box round anything or
    click it, type or dictate the change, and press "Copy notes for Claude"; the paste says which
    section and element each note is on and where its box is. Works on any HTML file. Nothing
    leaves the Mac."""
    src = os.path.realpath(os.path.expanduser(args.file))
    if not os.path.isfile(src) or not src.lower().endswith((".html", ".htm")):
        fail("give it an .html file.")
    script = open(os.path.join(SKILL_DIR, "markup.js")).read()
    page = open(src, errors="ignore").read()
    import hashlib
    build = hashlib.sha1(page.encode("utf-8", "ignore")).hexdigest()[:10]      # changes when the design does
    tag = f'<script>window.__markupBuild="{build}";</script>\n<script>\n' + script + "\n</script>\n"
    low = page.lower()
    at = low.rfind("</body>")
    page = page[:at] + tag + page[at:] if at >= 0 else page + tag
    out = re.sub(r"\.html?$", "", src, flags=re.I) + "-markup.html"
    with open(out, "w") as f:
        f.write(page)
    print(out)
    if not args.no_open:
        cmd = ["open", "-a", "Google Chrome", out]
        if args.profile:
            cmd = ["open", "-na", "Google Chrome", "--args", "--profile-directory=" + args.profile, "file://" + urllib.parse.quote(out)]
        if subprocess.run(cmd, capture_output=True, timeout=20).returncode == 0:
            print("Opened in Chrome.")
        else:
            subprocess.run(["open", out], capture_output=True, timeout=20)
            print("Chrome isn't installed, so it opened in the default browser. `notes` can only read Chrome: "
                  "ask the user to press Copy notes for Claude and paste them.")
    return 0


def _chrome_markup_notes(profile):
    """Every "markup:" entry in one Chrome profile's saved page data, the newest write winning:
    {key: notes list or None if cleared}. Reads Chrome's write-ahead log and the .ldb table files
    Chrome packs older writes into. Looks only at keys written by markup.js. Reads only."""
    import struct
    folder = os.path.join(HOME, "Library", "Application Support", "Google", "Chrome", profile, "Local Storage", "leveldb")

    def varint(b, i):
        n = shift = 0
        while True:
            c = b[i]; i += 1
            n |= (c & 0x7F) << shift
            if not c & 0x80:
                return n, i
            shift += 7

    def unsnappy(src):
        size, i = varint(src, 0)
        out = bytearray()
        while i < len(src):
            tag = src[i]; i += 1
            kind = tag & 3
            if kind == 0:                                   # a run of plain bytes
                ln = tag >> 2
                if ln >= 60:
                    nb = ln - 59
                    ln = int.from_bytes(src[i:i + nb], "little"); i += nb
                ln += 1
                out += src[i:i + ln]; i += ln
                continue
            if kind == 1:                                   # a copy of bytes already written
                ln = ((tag >> 2) & 7) + 4
                off = ((tag >> 5) << 8) | src[i]; i += 1
            elif kind == 2:
                ln = (tag >> 2) + 1
                off = int.from_bytes(src[i:i + 2], "little"); i += 2
            else:
                ln = (tag >> 2) + 1
                off = int.from_bytes(src[i:i + 4], "little"); i += 4
            start = len(out) - off
            for k in range(ln):
                out.append(out[start + k])
        if len(out) != size:
            raise ValueError("bad block")
        return bytes(out)

    def block(data, off, size):
        raw = data[off:off + size]
        return unsnappy(raw) if data[off + size] == 1 else raw

    def entries(blk):
        end = len(blk) - 4 - 4 * struct.unpack("<I", blk[-4:])[0]
        i, key = 0, b""
        while i < end:
            shared, i = varint(blk, i)
            fresh, i = varint(blk, i)
            vlen, i = varint(blk, i)
            key = key[:shared] + blk[i:i + fresh]; i += fresh
            yield key, blk[i:i + vlen]
            i += vlen

    def table(path):
        """(key, sequence, kind, value) for every entry in one packed table file."""
        data = open(path, "rb").read()
        if len(data) < 48 or data[-8:] != bytes.fromhex("57fb808b247547db"):
            return
        foot = data[-48:]
        _o, i = varint(foot, 0); _s, i = varint(foot, i)
        index_off, i = varint(foot, i); index_size, i = varint(foot, i)
        for _k, handle in entries(block(data, index_off, index_size)):
            off, j = varint(handle, 0); size, j = varint(handle, j)
            for ikey, val in entries(block(data, off, size)):
                if len(ikey) >= 8:
                    tail = struct.unpack("<Q", ikey[-8:])[0]
                    yield ikey[:-8], tail >> 8, tail & 0xFF, val

    def log(path):
        """(key, sequence, kind, value) for every write in one write-ahead log."""
        data = open(path, "rb").read()
        recs, cur, pos = [], b"", 0
        while pos + 7 <= len(data):
            left = 32768 - (pos % 32768)
            if left < 7:
                pos += left
                continue
            length, kind = struct.unpack("<HB", data[pos + 4:pos + 7])
            body = data[pos + 7:pos + 7 + length]
            pos += 7 + length
            if kind == 0 and length == 0:
                pos += left - 7 if left > 7 else 0
                continue
            if kind == 1:
                recs.append(body)
            elif kind == 2:
                cur = body
            elif kind == 3:
                cur += body
            elif kind == 4:
                recs.append(cur + body); cur = b""
        for rec in recs:
            try:
                seq, count = struct.unpack("<QI", rec[:12]); i = 12
                for n in range(count):
                    kind = rec[i]; i += 1
                    klen, i = varint(rec, i); key = rec[i:i + klen]; i += klen
                    val = b""
                    if kind == 1:
                        vlen, i = varint(rec, i); val = rec[i:i + vlen]; i += vlen
                    yield key, seq + n, kind, val
            except Exception:
                continue

    best = {}
    for path in glob.glob(os.path.join(folder, "*.ldb")) + glob.glob(os.path.join(folder, "*.log")):
        try:
            rows = list(table(path) if path.endswith(".ldb") else log(path))
        except Exception:                       # a file Chrome removed or is still writing
            continue
        for key, seq, kind, val in rows:
            if b"markup:" not in key:
                continue
            name = key.split(b"\x01", 1)[-1].decode("latin-1", "replace")
            if name in best and best[name][0] >= seq:
                continue
            notes = None
            if kind == 1:
                try:
                    text = val[1:].decode("utf-16-le", "replace") if val[:1] == b"\x00" else val[1:].decode("latin-1")
                    notes = json.loads(text)
                except ValueError:
                    continue
            best[name] = (seq, notes)
    return {name: notes for name, (_seq, notes) in best.items()}


def cmd_notes(args):
    """Read the mark-up notes for a design straight out of Chrome, so nobody has to paste them. Give
    it the -markup.html file. Prints each note with its section, element and box, and saves them
    beside the page as JSON. Reads only. Looks in every Chrome profile unless one is named."""
    page = os.path.realpath(os.path.expanduser(args.file))
    if not os.path.isfile(page):
        fail("give it the -markup.html file that `markup` made.")
    m = re.search(r'__markupBuild="([0-9a-f]+)"', open(page, errors="ignore").read())
    chrome = os.path.join(HOME, "Library", "Application Support", "Google", "Chrome")
    profiles = [args.profile] if args.profile else [
        os.path.relpath(p, chrome).split(os.sep)[0]
        for p in glob.glob(os.path.join(chrome, "*", "Local Storage", "leveldb"))]
    mine = {}
    for profile in profiles:
        for k, v in _chrome_markup_notes(profile).items():
            if page in urllib.parse.unquote(k) and (v or k not in mine):
                mine[k] = v
    key = next((k for k in mine if m and k.endswith("@" + m.group(1))), None)
    if key is None and not m and mine:
        key = sorted(mine)[-1]
    notes = [n for n in (mine.get(key) or []) if (n.get("text") or "").strip()] if key else []
    older = [k for k in mine if k != key and mine[k]]
    if not notes:
        print("No notes found for this version of the page in Chrome."
              + (f" ({len(older)} earlier version(s) of the page have notes.)" if older else "")
              + " If the user says they left some, ask them to press Copy notes for Claude and paste them.")
        return 1
    for i, n in enumerate(notes, 1):
        print(f"{i}. {n['text'].strip()}")
        print(f"   in: {n.get('section')} | on: \"{(n.get('what') or '')[:80]}\" | box {n['w']}x{n['h']} at x{n['x']},y{n['y']} | page {n.get('width')}px | {n.get('path')}")
    out = re.sub(r"\.html?$", "", page, flags=re.I) + "-notes.json"
    with open(out, "w") as f:
        json.dump(notes, f, indent=1, ensure_ascii=False)
    print(f"\n{len(notes)} notes, saved to {out}")
    return 0


def cmd_status(_args):
    print(say_limits(latest_limits()))
    if os.path.isfile(USAGE_LOG):
        rows = list(csv.DictReader(open(USAGE_LOG)))
        print(f"\nDesign jobs sent to GPT so far: {len(rows)}. Latest:")
        for r in rows[-8:]:
            cost = r.get("five_hour_cost") or "?"
            print(f"  {r['when']}  {r['job']}  {r['mode']}/{r['effort']}  {r['minutes']} min  "
                  f"cost {cost} points of the 5-hour window")
    else:
        print("\nNo design jobs sent to GPT yet.")
    return 0


def cmd_lock(args):
    if args.job:
        check_lock(job_path(args.job), quiet=False)
        return 0
    job = os.path.join(DESIGN_ROOT, f"lock-check-{os.getpid()}")      # a throwaway job, removed below
    os.makedirs(job)
    try:
        check_lock(os.path.realpath(job), quiet=False)
    finally:
        shutil.rmtree(job, ignore_errors=True)
    return 0


def main():
    ap = argparse.ArgumentParser(description="Hand a design job to GPT (Codex) from Claude Code.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("new"); p.add_argument("slug"); p.set_defaults(fn=cmd_new)
    for name, fn in (("run", cmd_run), ("revise", cmd_revise)):
        p = sub.add_parser(name)
        p.add_argument("job")
        if name == "revise":
            p.add_argument("change")
        p.add_argument("--effort", choices=EFFORTS, default="medium")
        p.add_argument("--image", action="append", help="a screenshot or reference inside the job folder")
        p.add_argument("--force", action="store_true", help="run even when the allowance guard says stop")
        p.add_argument("--no-window", action="store_true", help="don't open the live feed window (only if the user asks)")
        p.set_defaults(fn=fn)
    p = sub.add_parser("shots"); p.add_argument("job"); p.add_argument("files", nargs="+"); p.set_defaults(fn=cmd_shots)
    p = sub.add_parser("watch"); p.add_argument("job", nargs="?")
    p.add_argument("--window", action="store_true", help="set by the pop-up window: close it when the job ends")
    p.set_defaults(fn=cmd_watch)
    p = sub.add_parser("markup"); p.add_argument("file")
    p.add_argument("--no-open", action="store_true"); p.add_argument("--profile", help="a Chrome profile folder, like 'Profile 1'")
    p.set_defaults(fn=cmd_markup)
    p = sub.add_parser("notes"); p.add_argument("file"); p.add_argument("--profile", help="a Chrome profile folder, like 'Profile 1'")
    p.set_defaults(fn=cmd_notes)
    p = sub.add_parser("status"); p.set_defaults(fn=cmd_status)
    p = sub.add_parser("lock"); p.add_argument("job", nargs="?"); p.set_defaults(fn=cmd_lock)
    args = ap.parse_args()
    sys.exit(args.fn(args) or 0)


if __name__ == "__main__":
    main()
