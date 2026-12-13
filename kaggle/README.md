# Running the models on Kaggle (best results)

The app works with small local models (Ollama, `qwen3:8b`), but larger models on Kaggle write
better text and read board photos more accurately. Kaggle gives about 30 free GPU hours a week.

The first cell has a `MODE` switch:

| | Local (Ollama) | Kaggle `MODE = "best"` (default) | Kaggle `MODE = "fast"` |
|---|---|---|---|
| Text model | qwen3:8b | **Qwen2.5-VL-32B-AWQ** (both GPUs) | Qwen3-14B-AWQ (GPU 0) |
| Vision model | qwen2.5vl:7b | the same 32B model, photos at 2048 px | Qwen2.5-VL-7B-AWQ (GPU 1) |
| First start | – | 20–30 min (downloads ~20 GB) | 10–15 min |

"best" uses one 32B model for both writing and reading photos, so it reads the small chip
markings that a 7B model misses. Each component is also re-read in a close-up crop. Use "fast"
when you are short on GPU hours or "best" fails to start.

(Qwen3-VL would be newer, but it needs a newer GPU than Kaggle's free T4s.)

## Steps

1. Sign in at kaggle.com and verify your phone number (needed for GPUs and Internet).
2. **Create → New Notebook → File → Import Notebook** and upload `kaggle/hw-doc-agent-models.ipynb`.
3. Open the right panel → **Session options**: Accelerator **GPU T4 x2**, Internet **On**.
4. Optional, recommended: **Add-ons → Secrets → Add secret** with the name `HWDOC_API_KEY` and a
   long random value, then tick it for this notebook. The key then stays the same every session.
5. **Run all**. Wait for the line `Ready after ... s` and the printed `.env` lines.
6. Copy the printed lines into the project's `.env`, replacing the old `LLM_*` / `VLM_*` lines.
   In "best" mode they look like:
   ```
   LLM_BASE_URL=https://....trycloudflare.com/v1
   LLM_MODEL=qwen2.5-vl-32b
   LLM_API_KEY=...
   LLM_TIMEOUT_SECONDS=600
   VLM_BASE_URL=https://....trycloudflare.com/v1
   VLM_MODEL=qwen2.5-vl-32b
   VLM_API_KEY=...
   VLM_TIMEOUT_SECONDS=600
   VLM_MAX_SIDE=2048
   ```
7. Restart the API and the worker. The top bar shows "LLM: online" and "Vision: online".
8. In the app: **Read images again**, then **Read files again**, then **Write documents**.

Keep the notebook tab open while you work. The tunnel URLs change every session, so repeat
step 6 each time. When you're done, stop the session to save GPU quota.

## If something fails

- **"The 32B model did not fit. Switching to MODE = "fast"":** nothing to do. The notebook starts
  the 14B + 7B models by itself; copy the `.env` lines it prints as usual.
- **"Not ready after 40 minutes":** set `MODE = "fast"` in the first cell and **Run all** again.
- **A server stopped:** the cell prints the end of `/kaggle/working/vllm_<name>.log`. Out of
  memory → lower `max_len` for that server in the first cell and run again.
- **"No GPU" / pip errors:** check step 3 (GPU T4 x2 and Internet on).
- **"Name or service not known" in the test cell:** the tunnel address takes a minute to appear;
  the cell retries by itself. Run it again if it still fails.
- **The app keeps "waiting for LLM":** the `.env` URL must end in `/v1`, and the API and worker
  must be restarted after editing `.env`.
