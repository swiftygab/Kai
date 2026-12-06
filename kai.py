#!/usr/bin/env python3
"""Kai - offline AI assistant for Termux. Stdlib only.

  kai                  chat (asks for a model on first run)
  kai "question"       one-shot answer
  cmd | kai "explain"  pipe input in
  kai --model          pick or download a different model
In chat: /help /clear /model /exit

Env: KAI_MODEL_PATH, KAI_MODELS_DIR, KAI_PORT, KAI_CTX, HF_TOKEN, NO_COLOR
"""
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

try:
    import readline  # arrow keys + history in the prompt
    HAS_RL = True
except ImportError:
    HAS_RL = False

VERSION = "1.0"
PORT = os.environ.get("KAI_PORT", "8080")
BASE = f"http://127.0.0.1:{PORT}"
CTX = os.environ.get("KAI_CTX", "2048")
MODELS_DIR = os.path.expanduser(os.environ.get("KAI_MODELS_DIR", "~/models"))
CURRENT = os.path.join(MODELS_DIR, ".current")
HERE = os.path.dirname(os.path.realpath(__file__))
try:
    with open(os.path.join(HERE, "prompt.txt")) as f:
        SYSTEM = f.read().strip()
except OSError:
    SYSTEM = "You are Kai, a concise assistant in a Termux terminal."

# ---------- look & feel ----------

TTY = sys.stdout.isatty() and not os.environ.get("NO_COLOR")


def c(code):
    return f"\033[{code}m" if TTY else ""


RST, BOLD = c(0), c(1)
CYAN, MAG, GRN = c("38;5;81"), c("38;5;177"), c("38;5;114")
YEL, RED, GRAY = c("38;5;221"), c("38;5;203"), c("38;5;245")
BLUE = c("38;5;75")

BANNER = [
    (CYAN, "╦╔═  ╔═╗  ╦"),
    (BLUE, "╠╩╗  ╠═╣  ║"),
    (MAG,  "╩ ╩  ╩ ╩  ╩"),
]


def width():
    return max(30, min(shutil.get_terminal_size((44, 24)).columns, 70))


def info(msg):
    print(f"{CYAN}●{RST} {msg}")


def warn(msg):
    print(f"{YEL}!{RST} {msg}")


def fail(msg):
    print(f"{RED}✗{RST} {msg}")


def rule():
    print(GRAY + "─" * width() + RST)


def prompt_str(text):
    if HAS_RL and TTY:  # tell readline the escape codes take no width
        return f"\001{CYAN}{BOLD}\002{text}\001{RST}\002"
    return f"{CYAN}{BOLD}{text}{RST}"


def trim(s, n):
    return s if len(s) <= n else s[: n - 1] + "…"


def banner(model):
    print()
    taglines = ["offline AI for Termux", f"v{VERSION}", "● runs on your phone"]
    for (col, line), tag in zip(BANNER, taglines):
        print(f"  {col}{BOLD}{line}{RST}    {GRAY}{tag}{RST}")
    print()
    if model:
        print(f"  {GRAY}model{RST}  {trim(os.path.basename(model), width() - 12)}")
    print(f"  {GRAY}type{RST}   {BOLD}/help{RST} for commands")
    rule()


class Spinner:
    FRAMES = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"

    def __init__(self, text):
        self.text = text
        self._stop = threading.Event()
        self._t = None

    def start(self):
        if not TTY:
            return self
        self._t = threading.Thread(target=self._run, daemon=True)
        self._t.start()
        return self

    def _run(self):
        i = 0
        while not self._stop.is_set():
            sys.stdout.write(f"\r{CYAN}{self.FRAMES[i % 10]}{RST} {GRAY}{self.text}{RST}")
            sys.stdout.flush()
            i += 1
            self._stop.wait(0.08)

    def stop(self):
        if self._t:
            self._stop.set()
            self._t.join()
            self._t = None
            sys.stdout.write("\r\033[K")
            sys.stdout.flush()


def progress(done, total, started):
    bar_w = max(8, width() - 30)
    frac = done / total if total else 0
    fill = int(bar_w * frac)
    speed = done / max(time.time() - started, 0.1)
    line = (f"\r{CYAN}{'█' * fill}{GRAY}{'░' * (bar_w - fill)}{RST} "
            f"{int(frac * 100):3d}% {fmt(done)}/{fmt(total)} {GRAY}{fmt(speed)}/s{RST}\033[K"
            if TTY else f"\r{int(frac * 100)}% {fmt(done)}/{fmt(total)}")
    sys.stdout.write(line)
    sys.stdout.flush()


# ---------- model management ----------

def hf_req(url):
    h = {"User-Agent": "kai-termux"}
    if os.environ.get("HF_TOKEN"):
        h["Authorization"] = "Bearer " + os.environ["HF_TOKEN"]
    return urllib.request.Request(url, headers=h)


def local_models():
    os.makedirs(MODELS_DIR, exist_ok=True)
    return sorted(f for f in os.listdir(MODELS_DIR) if f.endswith(".gguf"))


def current_model():
    p = os.environ.get("KAI_MODEL_PATH")
    if p:
        p = os.path.expanduser(p)
        return p if os.path.exists(p) else None
    try:
        name = open(CURRENT).read().strip()
    except OSError:
        name = ""
    if name and os.path.exists(os.path.join(MODELS_DIR, name)):
        return os.path.join(MODELS_DIR, name)
    ms = local_models()
    return os.path.join(MODELS_DIR, ms[0]) if ms else None


def fmt(n):
    return f"{n / 1e9:.2f}GB" if n >= 1e9 else f"{n / 1e6:.0f}MB"


def download(url, dest):
    part = dest + ".part"
    have = os.path.getsize(part) if os.path.exists(part) else 0
    req = hf_req(url)
    if have:
        req.add_header("Range", f"bytes={have}-")
    started = time.time()
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            total = int(r.headers.get("Content-Length", 0))
            if have and r.status == 206:
                mode, total = "ab", total + have
            else:
                mode, have = "wb", 0
            done, last = have, 0
            with open(part, mode) as f:
                while True:
                    chunk = r.read(1 << 20)
                    if not chunk:
                        break
                    f.write(chunk)
                    done += len(chunk)
                    if time.time() - last > 0.3:
                        progress(done, total, started)
                        last = time.time()
            progress(done, total, started)
        print()
    except urllib.error.HTTPError as e:
        print()
        if e.code == 416 and have:
            os.replace(part, dest)
            return True
        if e.code in (401, 403):
            fail("Access denied. Gated model? Run: export HF_TOKEN=hf_...")
        else:
            fail(f"Download failed (HTTP {e.code}).")
        return False
    except (KeyboardInterrupt, Exception) as e:
        print()
        warn(f"Download interrupted ({type(e).__name__}). Run again to resume.")
        return False
    os.replace(part, dest)
    info(f"Saved {GRN}{os.path.basename(dest)}{RST}")
    return True


def fetch_model(s):
    s = s.strip().rstrip("/")
    if s.startswith("https://huggingface.co/") and ".gguf" not in s:
        s = s[len("https://huggingface.co/"):]
    if s.startswith("http") and ".gguf" in s:
        url = s.replace("/blob/", "/resolve/").split("?")[0]
        name = os.path.basename(urllib.parse.urlparse(url).path)
    else:
        sp = Spinner("looking up repo").start()
        try:
            with urllib.request.urlopen(
                hf_req(f"https://huggingface.co/api/models/{s}?blobs=true"), timeout=30
            ) as r:
                data = json.load(r)
        except Exception as e:
            sp.stop()
            fail(f"Could not load '{s}': {e}")
            return None
        sp.stop()
        files = [x for x in data.get("siblings", [])
                 if x["rfilename"].endswith(".gguf") and "mmproj" not in x["rfilename"]]
        if not files:
            fail("No .gguf files in that repo.")
            return None
        print()
        for i, x in enumerate(files, 1):
            print(f" {CYAN}{i:>2}{RST}  {trim(x['rfilename'], width() - 14)} "
                  f"{GRAY}{fmt(x.get('size') or 0)}{RST}")
        print(f"\n {GRAY}tip: Q4_K_M is a good balance of size and quality{RST}")
        pick = input(prompt_str("file # ❯ ")).strip()
        if not (pick.isdigit() and 1 <= int(pick) <= len(files)):
            return None
        name = files[int(pick) - 1]["rfilename"]
        url = f"https://huggingface.co/{s}/resolve/main/{name}"
        name = os.path.basename(name)
    os.makedirs(MODELS_DIR, exist_ok=True)
    dest = os.path.join(MODELS_DIR, name)
    if os.path.exists(dest) or download(url, dest):
        return name
    return None


def pick_model():
    ms = local_models()
    print()
    rule()
    print(f" {BOLD}Choose a model{RST}")
    rule()
    for i, m in enumerate(ms, 1):
        print(f" {CYAN}{i:>2}{RST}  {trim(m, width() - 16)} {GRN}installed{RST}")
    print(f"\n Paste a {BOLD}Hugging Face repo{RST} or a direct {BOLD}.gguf{RST} link")
    print(f" {GRAY}e.g. bartowski/Qwen2.5-1.5B-Instruct-GGUF   (q = quit){RST}\n")
    while True:
        try:
            s = input(prompt_str("model ❯ ")).strip()
        except (EOFError, KeyboardInterrupt):
            print()
            sys.exit(0)
        if s.lower() == "q":
            sys.exit(0)
        if not s:
            continue
        if s.isdigit() and 1 <= int(s) <= len(ms):
            name = ms[int(s) - 1]
            break
        name = fetch_model(s)
        if name:
            break
    with open(CURRENT, "w") as f:
        f.write(name)
    return os.path.join(MODELS_DIR, name)


# ---------- server ----------

def server_up():
    try:
        urllib.request.urlopen(BASE + "/health", timeout=2)
        return True
    except Exception:
        return False


LOG = os.path.join(MODELS_DIR, "server.log")


def start_server(model):
    if server_up():
        return
    if not shutil.which("llama-server"):
        fail("llama-server not found. Run: pkg install llama-cpp")
        sys.exit(1)
    sp = Spinner(f"loading {trim(os.path.basename(model), width() - 12)}").start()
    os.makedirs(MODELS_DIR, exist_ok=True)
    logf = open(LOG, "w")
    proc = subprocess.Popen(
        ["llama-server", "-m", model, "--port", PORT, "-c", CTX],
        stdout=logf, stderr=subprocess.STDOUT,
    )
    for _ in range(300):
        if server_up():
            sp.stop()
            return
        if proc.poll() is not None:  # crashed early
            break
        time.sleep(1)
    sp.stop()
    fail("Model server did not start.")
    try:
        tail = open(LOG).read().strip().splitlines()[-8:]
    except OSError:
        tail = []
    for ln in tail:
        print(f"  {GRAY}{trim(ln, width() - 2)}{RST}")
    warn("Common causes: model too big for RAM, incomplete download, or "
         "model too new (try pkg upgrade llama-cpp).")
    warn(f"Full log: {LOG}")
    sys.exit(1)


def switch_model():
    model = pick_model()
    subprocess.run(["pkill", "-f", "llama-server"], stderr=subprocess.DEVNULL)
    time.sleep(1)
    start_server(model)
    return model


# ---------- chat ----------

def ask(messages, header=True):
    body = json.dumps({
        "messages": [{"role": "system", "content": SYSTEM}] + messages,
        "stream": True,
        "max_tokens": 1024,
    }).encode()
    req = urllib.request.Request(
        BASE + "/v1/chat/completions", body, {"content-type": "application/json"}
    )
    state = {"code": False, "line": "", "cur": ""}

    def emit(t):
        for ch in t:
            if ch == "\n":
                if state["line"].strip().startswith("```"):
                    state["code"] = not state["code"]
                state["line"] = ""
                sys.stdout.write("\n")
                continue
            state["line"] += ch
            if state["line"].lstrip().startswith("`"):
                col = GRAY
            else:
                col = YEL if state["code"] else ""
            if col != state["cur"]:
                sys.stdout.write(RST + col)
                state["cur"] = col
            sys.stdout.write(ch)
        sys.stdout.flush()

    out, n, first, t0 = "", 0, True, time.time()
    sp = Spinner("thinking").start()
    t_first = t0
    try:
        with urllib.request.urlopen(req, timeout=600) as r:
            for raw in r:
                line = raw.decode("utf-8", "ignore").strip()
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                try:
                    t = json.loads(data)["choices"][0]["delta"].get("content") or ""
                except (ValueError, KeyError, IndexError):
                    continue
                if not t:
                    continue
                if first:
                    sp.stop()
                    first, t_first = False, time.time()
                    if header and TTY:
                        print(f"{MAG}{BOLD}◆ Kai{RST}")
                emit(t)
                out += t
                n += 1
    except KeyboardInterrupt:
        sp.stop()
        sys.stdout.write(RST)
        print(f"\n{GRAY}[stopped]{RST}")
        return out or None
    except Exception as e:
        sp.stop()
        sys.stdout.write(RST)
        print()
        fail(f"{e}")
        return None
    sp.stop()
    sys.stdout.write(RST + "\n")
    if TTY and header and n:
        dt = max(time.time() - t_first, 0.01)
        print(f"{GRAY}{time.time() - t0:.1f}s · {n / dt:.1f} tok/s{RST}")
    return out


HELP = [
    ("/help", "show this help"),
    ("/clear", "forget the conversation"),
    ("/model", "switch or download a model"),
    ("/exit", "quit (or Ctrl+D)"),
    ("Ctrl+C", "stop a reply"),
]


def show_help():
    print()
    for k, v in HELP:
        print(f"  {CYAN}{k:<8}{RST} {GRAY}{v}{RST}")
    print()


def main():
    argv = sys.argv[1:]
    interactive_start = not argv and sys.stdin.isatty()
    if argv and argv[0] == "--model":
        model = switch_model()
        argv = argv[1:]
    else:
        model = current_model()
        if not model:
            if interactive_start or argv:
                warn("No model installed yet.")
            model = pick_model()
        start_server(model)

    piped = "" if sys.stdin.isatty() else sys.stdin.read()
    args = " ".join(argv)
    if args or piped:
        ask([{"role": "user", "content": (args + "\n\n" + piped).strip()}], header=False)
        return

    banner(model)
    history = []
    while True:
        try:
            q = input("\n" + prompt_str("❯ ")).strip()
        except (EOFError, KeyboardInterrupt):
            print(f"\n{GRAY}bye 👋{RST}")
            break
        if not q:
            continue
        if q in ("/exit", "/quit"):
            print(f"{GRAY}bye 👋{RST}")
            break
        if q == "/help":
            show_help()
            continue
        if q == "/clear":
            history = []
            if TTY:
                sys.stdout.write("\033[2J\033[H")
            banner(model)
            info("memory cleared")
            continue
        if q == "/model":
            model = switch_model()
            history = []
            banner(model)
            continue
        history.append({"role": "user", "content": q})
        print()
        reply = ask(history)
        if reply is None:
            history.pop()
        else:
            history.append({"role": "assistant", "content": reply})


if __name__ == "__main__":
    main()
