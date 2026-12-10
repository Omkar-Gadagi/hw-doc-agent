import json, sys
cells = []
def md(s): cells.append({"cell_type": "markdown", "metadata": {}, "source": s.strip("\n").splitlines(True)})
def code(s): cells.append({"cell_type": "code", "metadata": {}, "execution_count": None, "outputs": [], "source": s.strip("\n").splitlines(True)})

md("""
# hw-doc-agent: model server on Kaggle (2 × T4)

Runs the two models the app needs, each on its own T4 GPU, behind an OpenAI-compatible API:

| GPU | Model | Used for | Name in `.env` |
|---|---|---|---|
| 0 | Qwen3-14B-AWQ | writing document text | `LLM_MODEL=qwen3-14b` |
| 1 | Qwen2.5-VL-7B-Instruct-AWQ | reading board photos and scanned PDFs | `VLM_MODEL=qwen2.5-vl-7b` |

**Before you run:** Settings → Accelerator **GPU T4 x2**, Internet **On**. Optional: Add-ons → Secrets → `HWDOC_API_KEY`
(any long random string). Without it, a key is generated and printed below.

Then **Run all**. The first run takes about 10–15 minutes (install + model download). At the end, the notebook prints the lines to paste into the app's `.env`.
Keep this notebook running while you use the app. Kaggle stops idle sessions, and the weekly GPU quota is about 30 hours.
""")

code("""
# Settings. Change the models here if you like (they must fit one 16 GB T4 each).
TEXT_MODEL   = "Qwen/Qwen3-14B-AWQ"                  # best quality that fits a T4
TEXT_NAME    = "qwen3-14b"
VISION_MODEL = "Qwen/Qwen2.5-VL-7B-Instruct-AWQ"
VISION_NAME  = "qwen2.5-vl-7b"
TEXT_PORT, VISION_PORT = 8000, 8001
MAX_LEN_TEXT, MAX_LEN_VISION = 12288, 8192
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
env_base.update(VLLM_USE_V1="0", VLLM_WORKER_MULTIPROC_METHOD="spawn", PATH=f"{VENV}/bin:" + os.environ["PATH"])

def serve(gpu, model, name, port, max_len, extra=()):
    env = dict(env_base, CUDA_VISIBLE_DEVICES=str(gpu))
    log = open(f"/kaggle/working/vllm_{name}.log", "w")
    cmd = [VENV_PY, "-m", "vllm.entrypoints.openai.api_server",
           "--model", model, "--served-model-name", name,
           "--host", "0.0.0.0", "--port", str(port), "--api-key", API_KEY,
           "--dtype", "half", "--quantization", "awq",
           "--max-model-len", str(max_len), "--gpu-memory-utilization", "0.92",
           "--enforce-eager", *extra]
    return subprocess.Popen(cmd, env=env, stdout=log, stderr=subprocess.STDOUT)


text_proc = serve(0, TEXT_MODEL, TEXT_NAME, TEXT_PORT, MAX_LEN_TEXT)
# No --mm-processor-kwargs: the image processor in this vLLM/transformers pair rejects
# min/max_pixels overrides. The app already sends images at most 1280 px on the long side.
vision_proc = serve(1, VISION_MODEL, VISION_NAME, VISION_PORT, MAX_LEN_VISION,
                    extra=("--limit-mm-per-prompt", "image=1"))
print("Starting… logs in /kaggle/working/vllm_*.log")
""")

code("""
import time, urllib.request, json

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
    if text_proc.poll() is not None:
        show_log(TEXT_NAME)
        raise RuntimeError(f"{TEXT_NAME} server stopped: see the log above")
    if VISION_OK and vision_proc.poll() is not None:
        show_log(VISION_NAME)
        print(f"\\n{VISION_NAME} failed. Carrying on with the text model only; keep reading images with local Ollama.")
        VISION_OK = False
    t = ready(TEXT_PORT)
    v = ready(VISION_PORT) if VISION_OK else None
    if t and (v or not VISION_OK):
        print(f"Ready after {time.time() - start:.0f} s:", t, v or "(no vision model)")
        break
    if time.time() - start > 1800:
        raise RuntimeError("Not ready after 30 minutes: see /kaggle/working/vllm_*.log")
    time.sleep(15)
""")

code("""
import re, subprocess, time

def tunnel(port):
    p = subprocess.Popen(["/kaggle/working/cloudflared", "tunnel", "--no-autoupdate", "--url", f"http://localhost:{port}"],
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    for line in p.stdout:
        m = re.search(r"https://[a-z0-9-]+\\.trycloudflare\\.com", line)
        if m:
            return p, m.group(0)
    raise RuntimeError("cloudflared did not print a URL")

text_tunnel, TEXT_URL = tunnel(TEXT_PORT)
vision_tunnel, VISION_URL = tunnel(VISION_PORT) if VISION_OK else (None, None)
time.sleep(5)
print("Paste these lines into hw-doc-agent/.env, then restart the API and the worker:\\n")
print(f"LLM_BASE_URL={TEXT_URL}/v1")
print(f"LLM_MODEL={TEXT_NAME}")
print(f"LLM_API_KEY={API_KEY}")
print("LLM_TIMEOUT_SECONDS=300")
if VISION_OK:
    print(f"VLM_BASE_URL={VISION_URL}/v1")
    print(f"VLM_MODEL={VISION_NAME}")
    print(f"VLM_API_KEY={API_KEY}")
    print("VLM_TIMEOUT_SECONDS=300")
else:
    print("VLM_BASE_URL=http://localhost:11434/v1")
    print("VLM_MODEL=qwen2.5vl:7b")
    print("VLM_API_KEY=ollama")
    print("# vision stays on your laptop (Ollama must be running)")
""")

code("""
# Quick test of the models through the public URLs.
import json, urllib.request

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

import time, urllib.error
print("text  :", chat(TEXT_URL, TEXT_NAME, "Say 'text model OK' and nothing else. /no_think"))
if VISION_OK:
    print("vision:", chat(VISION_URL, VISION_NAME, "Say 'vision model OK' and nothing else."))
""")

code("""
# Keep the session alive and show if a server dies. Stop this cell (or the session) when done.
import time
watch = [(text_proc, TEXT_NAME), (text_tunnel, "text tunnel")]
if VISION_OK:
    watch += [(vision_proc, VISION_NAME), (vision_tunnel, "vision tunnel")]
while True:
    for p, name in watch:
        if p.poll() is not None:
            print(f"{name} stopped. Re-run the notebook.")
    time.sleep(60)
""")

nb = {"cells": cells, "metadata": {"kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
      "language_info": {"name": "python"}, "kaggle": {"accelerator": "nvidiaTeslaT4", "isInternetEnabled": True}},
      "nbformat": 4, "nbformat_minor": 5}
json.dump(nb, open(sys.argv[1], "w"), indent=1)
