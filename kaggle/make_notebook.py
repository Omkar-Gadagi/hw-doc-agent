"""Writes hw-doc-agent-models.ipynb. Run: python make_notebook.py hw-doc-agent-models.ipynb

Inside the cell strings below, a notebook "\n" is written as "\\n" (this file is Python too).
"""

import json
import sys

cells = []


def md(s):
    cells.append({"cell_type": "markdown", "metadata": {}, "source": s.strip("\n").splitlines(True)})


def code(s):
    cells.append(
        {
            "cell_type": "code",
            "metadata": {},
            "execution_count": None,
            "outputs": [],
            "source": s.strip("\n").splitlines(True),
        }
    )


md("""
# hw-doc-agent: model server on Kaggle (2 × T4)

Runs the AI models the app needs behind an OpenAI-compatible API. Pick a mode in the first cell:

| MODE | GPUs | Model(s) | Use it for |
|---|---|---|---|
| `"best"` (default) | both T4s together | **Qwen2.5-VL-32B-Instruct-AWQ** reads the board photos *and* writes the documents | best accuracy: reads small chip markings far better than 7B |
| `"fast"` | one model per T4 | Qwen3-14B-AWQ (text) + Qwen2.5-VL-7B-AWQ (vision) | quicker answers; fallback if `"best"` fails |

**Before you run:** Settings → Accelerator **GPU T4 x2**, Internet **On**. Optional: Add-ons → Secrets → `HWDOC_API_KEY`
(any long random string). Without it, a key is generated and printed below.

Then **Run all**. The first run takes about 15–20 minutes (install + model download). At the end, the notebook prints the lines to paste into the app's `.env`.
Keep this notebook running while you use the app. Kaggle stops idle sessions, and the weekly GPU quota is about 30 hours.
""")

code("""
# Settings
MODE = "best"   # "best": one 32B vision model on both GPUs. "fast": 14B text + 7B vision, one per GPU.
                # If "best" does not fit in memory, the notebook switches to "fast" by itself.

def config(mode):
    # max_pixels caps the photo size the vision model accepts. vLLM tests start-up with the
    # biggest allowed photo (12.8 megapixels by default), which does not fit next to the 32B
    # model on two T4s. The app never sends more than IMAGE_SIDE px on the long side.
    if mode == "best":
        # One model for everything: the app's text and vision settings both point to it.
        servers = [dict(name="qwen2.5-vl-32b", model="Qwen/Qwen2.5-VL-32B-Instruct-AWQ", gpus="0,1",
                        port=8000, max_len=8192, vision=True, max_pixels=2048 * 1536, max_seqs=8)]
        return servers, "qwen2.5-vl-32b", "qwen2.5-vl-32b", 2048
    servers = [dict(name="qwen3-14b", model="Qwen/Qwen3-14B-AWQ", gpus="0", port=8000, max_len=12288,
                    vision=False, max_seqs=16),
               dict(name="qwen2.5-vl-7b", model="Qwen/Qwen2.5-VL-7B-Instruct-AWQ", gpus="1", port=8001,
                    max_len=8192, vision=True, max_pixels=1600 * 1200, max_seqs=8)]
    return servers, "qwen3-14b", "qwen2.5-vl-7b", 1600

SERVERS, TEXT_NAME, VISION_NAME, IMAGE_SIDE = config(MODE)

# T4 = compute capability 7.5: no bfloat16 and no vLLM V1 engine, so use a vLLM
# release that still has the V0 engine and run in float16.
VLLM_VERSION = "0.9.2"
TRANSFORMERS_VERSION = "4.53.3"  # the release vLLM 0.9.2 was built against
""")

code("""
# Kaggle's Python is 3.13, but vLLM 0.9.2 needs Python <= 3.12. uv downloads a separate
# Python 3.12 and installs vLLM there, leaving Kaggle's own packages alone (3-5 minutes).
import os, subprocess, sys
VENV = "/kaggle/working/vllm-env"
VENV_PY = f"{VENV}/bin/python"
CHECK = "import vllm, transformers, torch; print('vllm', vllm.__version__, '| transformers', transformers.__version__, '| torch', torch.__version__, '| CUDA', torch.cuda.is_available())"

def installed():
    if not os.path.exists(VENV_PY):
        return None
    r = subprocess.run([VENV_PY, "-c", CHECK], capture_output=True, text=True)
    ok = r.returncode == 0 and f"vllm {VLLM_VERSION} " in r.stdout and f"transformers {TRANSFORMERS_VERSION} " in r.stdout
    return r.stdout.strip() if ok else None

# Re-running in the same session keeps /kaggle/working: reuse a good environment, rebuild a broken one.
info = installed()
if info is None:
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", "uv"], check=True)
    subprocess.run(["uv", "venv", "--clear", "--python", "3.12", "--seed", VENV], check=True)
    subprocess.run(["uv", "pip", "install", "--python", VENV_PY, "-q",
                    f"vllm=={VLLM_VERSION}", f"transformers=={TRANSFORMERS_VERSION}"], check=True)
    info = installed()
    if info is None:
        raise RuntimeError("vLLM did not install correctly: see the output above")
else:
    print("Reusing the environment from an earlier run.")
print(info)
if not os.path.exists("/kaggle/working/cloudflared"):
    subprocess.run(["wget", "-q", "-O", "/kaggle/working/cloudflared",
                    "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64"], check=True)
    subprocess.run(["chmod", "+x", "/kaggle/working/cloudflared"], check=True)
print(subprocess.run(["nvidia-smi", "--query-gpu=index,name,memory.total", "--format=csv"], capture_output=True, text=True).stdout)
""")

code("""
import os, secrets
try:
    from kaggle_secrets import UserSecretsClient
    API_KEY = UserSecretsClient().get_secret("HWDOC_API_KEY")
except Exception:
    API_KEY = None
API_KEY = API_KEY or secrets.token_urlsafe(32)
""")

code("""
import os, subprocess, time
# Stop servers and tunnels left over from an earlier "Run all" in this session: they hold
# the GPUs' memory and the ports.
for pattern in ("vllm.entrypoints.openai.api_server", "cloudflared tunnel"):
    subprocess.run(["pkill", "-f", pattern])
time.sleep(5)
env_base = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "PYTHONHOME")}
env_base.update(VLLM_USE_V1="0", VLLM_WORKER_MULTIPROC_METHOD="spawn", PATH=f"{VENV}/bin:" + os.environ["PATH"],
                PYTORCH_CUDA_ALLOC_CONF="expandable_segments:True")

PATCH = '''
import json, os, sys
from huggingface_hub import snapshot_download
path = snapshot_download(sys.argv[1])
max_pixels = int(sys.argv[2])
cfg_file = os.path.join(path, "preprocessor_config.json")
if max_pixels and os.path.exists(cfg_file):
    cfg = json.load(open(cfg_file))
    cfg["max_pixels"] = max_pixels
    if isinstance(cfg.get("size"), dict) and "longest_edge" in cfg["size"]:
        cfg["size"]["longest_edge"] = max_pixels
    os.remove(cfg_file)  # a link into the download cache: write a real file instead
    json.dump(cfg, open(cfg_file, "w"), indent=1)
print(path)
'''

def prepare(s):
    # Download the model (cached after the first run) and cap the photo size it accepts.
    print(f"Downloading {s['model']} (the 32B model is about 20 GB: 5-15 minutes the first time) …")
    r = subprocess.run([VENV_PY, "-c", PATCH, s["model"], str(s.get("max_pixels", 0))],
                       capture_output=True, text=True, env=env_base)
    if r.returncode != 0:
        raise RuntimeError(f"Download of {s['model']} failed:\\n{r.stderr[-2000:]}")
    return r.stdout.strip().splitlines()[-1]

def serve(s):
    env = dict(env_base, CUDA_VISIBLE_DEVICES=s["gpus"])
    n_gpus = len(s["gpus"].split(","))
    path = prepare(s)
    log = open(f"/kaggle/working/vllm_{s['name']}.log", "w")
    cmd = [VENV_PY, "-m", "vllm.entrypoints.openai.api_server",
           "--model", path, "--served-model-name", s["name"],
           "--host", "0.0.0.0", "--port", str(s["port"]), "--api-key", API_KEY,
           "--dtype", "half", "--quantization", "awq",
           "--max-model-len", str(s["max_len"]), "--gpu-memory-utilization", "0.95",
           "--max-num-seqs", str(s["max_seqs"]), "--enforce-eager"]
    if n_gpus > 1:
        # Split the model over both T4s. Kaggle's T4s have no NVLink: use plain NCCL.
        cmd += ["--tensor-parallel-size", str(n_gpus), "--disable-custom-all-reduce"]
    if s["vision"]:
        # No --mm-processor-kwargs: this vLLM/transformers pair rejects min/max_pixels
        # overrides, so prepare() writes max_pixels into the model's own config instead.
        cmd += ["--limit-mm-per-prompt", "image=1"]
    return subprocess.Popen(cmd, env=env, stdout=log, stderr=subprocess.STDOUT)

procs = {s["name"]: serve(s) for s in SERVERS}
print("Starting", ", ".join(procs), "… logs in /kaggle/working/vllm_*.log")
""")

code("""
import json, subprocess, time, urllib.request

def ready(port):
    req = urllib.request.Request(f"http://localhost:{port}/v1/models", headers={"Authorization": f"Bearer {API_KEY}"})
    try:
        return json.load(urllib.request.urlopen(req, timeout=5))["data"][0]["id"]
    except Exception:
        return None

def show_log(name):
    text = open(f"/kaggle/working/vllm_{name}.log").read()
    errors = [l for l in text.splitlines() if "Error" in l or "error:" in l][:15]
    print(f"----- {name}: first error lines -----", *errors, f"----- {name}: end of log -----", text[-3000:], sep="\\n")

VISION_OK = True
start = time.time()
while True:
    for s in SERVERS:
        if procs[s["name"]].poll() is not None:
            show_log(s["name"])
            if s["name"] == TEXT_NAME and MODE == "best":
                print('\\nThe 32B model did not fit. Switching to MODE = "fast" (14B text + 7B vision) …\\n')
                subprocess.run(["pkill", "-f", "vllm.entrypoints.openai.api_server"])
                time.sleep(10)
                MODE = "fast"
                SERVERS, TEXT_NAME, VISION_NAME, IMAGE_SIDE = config(MODE)
                procs = {x["name"]: serve(x) for x in SERVERS}
                start = time.time()
                break
            if s["name"] == TEXT_NAME:
                raise RuntimeError(f"{s['name']} server stopped: see the log above.")
            if VISION_OK:
                print(f"\\n{s['name']} failed. Carrying on with the text model only; keep reading images with local Ollama.")
                VISION_OK = False
    up = {s["name"]: ready(s["port"]) for s in SERVERS if s["name"] == TEXT_NAME or VISION_OK}
    if all(up.values()):
        print(f"Ready after {time.time() - start:.0f} s:", ", ".join(up))
        break
    if time.time() - start > 2400:
        raise RuntimeError("Not ready after 40 minutes: see /kaggle/working/vllm_*.log")
    time.sleep(15)
""")

code("""
import re, subprocess, time

CLOUDFLARED = "/kaggle/working/cloudflared"
CF_URL = "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64"

def tunnel(port, tries=5):
    # cloudflared's output goes to a log file (a pipe nobody reads would fill up and stall it).
    # trycloudflare.com sometimes refuses a new tunnel for a moment: wait and try again.
    for attempt in range(1, tries + 1):
        log_path = f"/kaggle/working/cloudflared_{port}.log"
        log = open(log_path, "w")
        p = subprocess.Popen([CLOUDFLARED, "tunnel", "--no-autoupdate", "--url", f"http://localhost:{port}"],
                             stdout=log, stderr=subprocess.STDOUT)
        deadline = time.time() + 60
        while time.time() < deadline and p.poll() is None:
            m = re.search(r"https://[a-z0-9-]+\\.trycloudflare\\.com", open(log_path).read())
            if m:
                return p, m.group(0)
            time.sleep(2)
        p.kill()
        print(f"Tunnel attempt {attempt} for port {port} failed. cloudflared said:")
        print("\\n".join(open(log_path).read().splitlines()[-8:]))
        if attempt == 2:  # maybe a broken download from an earlier run: fetch it again
            subprocess.run(["wget", "-q", "-O", CLOUDFLARED, CF_URL], check=False)
            subprocess.run(["chmod", "+x", CLOUDFLARED], check=False)
        time.sleep(20 * attempt)
    raise RuntimeError(f"No tunnel after {tries} tries: see /kaggle/working/cloudflared_{port}.log")

port_of = {s["name"]: s["port"] for s in SERVERS}
tunnels, URL = {}, {}
for name in dict.fromkeys([TEXT_NAME] + ([VISION_NAME] if VISION_OK else [])):
    tunnels[name], URL[name] = tunnel(port_of[name])
TEXT_URL = URL[TEXT_NAME]
VISION_URL = URL.get(VISION_NAME)
time.sleep(5)
print("Paste these lines into hw-doc-agent/.env, then restart the API and the worker:\\n")
print(f"LLM_BASE_URL={TEXT_URL}/v1")
print(f"LLM_MODEL={TEXT_NAME}")
print(f"LLM_API_KEY={API_KEY}")
print("LLM_TIMEOUT_SECONDS=600")
if VISION_OK:
    print(f"VLM_BASE_URL={VISION_URL}/v1")
    print(f"VLM_MODEL={VISION_NAME}")
    print(f"VLM_API_KEY={API_KEY}")
    print("VLM_TIMEOUT_SECONDS=600")
    print(f"VLM_MAX_SIDE={IMAGE_SIDE}")
else:
    print("VLM_BASE_URL=http://localhost:11434/v1")
    print("VLM_MODEL=qwen2.5vl:7b")
    print("VLM_API_KEY=ollama")
    print("VLM_MAX_SIDE=1280")
    print("# vision stays on your laptop (Ollama must be running)")
""")

code("""
# Quick test of the models through the public URLs.
import json, time, urllib.error, urllib.request

def chat(url, model, content):
    body = json.dumps({"model": model, "max_tokens": 60, "temperature": 0,
                       "messages": [{"role": "user", "content": content}]}).encode()
    req = urllib.request.Request(f"{url}/v1/chat/completions", data=body,
                                 headers={"Authorization": f"Bearer {API_KEY}", "Content-Type": "application/json"})
    # A new trycloudflare.com address can take a minute to appear in DNS: retry until then.
    for attempt in range(12):
        try:
            return json.load(urllib.request.urlopen(req, timeout=120))["choices"][0]["message"]["content"]
        except urllib.error.URLError as exc:
            if attempt == 11:
                raise
            print(f"  {url} not reachable yet ({exc.reason}); retrying in 10 s")
            time.sleep(10)

print("text  :", chat(TEXT_URL, TEXT_NAME, "Say 'text model OK' and nothing else. /no_think"))
if VISION_OK and VISION_NAME != TEXT_NAME:
    print("vision:", chat(VISION_URL, VISION_NAME, "Say 'vision model OK' and nothing else."))
""")

code("""
# Keep the session alive and show if a server dies. Stop this cell (or the session) when done.
import time
watch = [(p, name) for name, p in procs.items()] + [(t, f"tunnel for {name}") for name, t in tunnels.items()]
while True:
    for p, name in watch:
        if p.poll() is not None:
            print(f"{name} stopped. Re-run the notebook.")
    time.sleep(60)
""")

nb = {
    "cells": cells,
    "metadata": {
        "kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
        "language_info": {"name": "python"},
        "kaggle": {"accelerator": "nvidiaTeslaT4", "isInternetEnabled": True},
    },
    "nbformat": 4,
    "nbformat_minor": 5,
}
with open(sys.argv[1], "w", encoding="utf-8", newline="\n") as fh:
    json.dump(nb, fh, indent=1)
