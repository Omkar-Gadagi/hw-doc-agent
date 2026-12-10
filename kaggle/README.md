# Running the models on Kaggle (best results)

The app works with small local models (Ollama, `qwen3:8b`), but larger models on Kaggle write
better text and read board photos more accurately. Kaggle gives about 30 free GPU hours a week.

| | Local (Ollama) | Kaggle (this notebook) |
|---|---|---|
| Text model | qwen3:8b | **Qwen3-14B-AWQ** (GPU 0) |
| Vision model | qwen2.5vl:7b (resized images) | **Qwen2.5-VL-7B-AWQ** at full 1280 px (GPU 1) |
| Speed per document | 3–6 min | about 1 min |

## Steps

1. Sign in at kaggle.com and verify your phone number (needed for GPUs and Internet).
2. **Create → New Notebook → File → Import Notebook** and upload `kaggle/hw-doc-agent-models.ipynb`.
3. Open the right panel → **Session options**: Accelerator **GPU T4 x2**, Internet **On**.
4. Optional, recommended: **Add-ons → Secrets → Add secret** with the name `HWDOC_API_KEY` and a
   long random value, then tick it for this notebook. The key then stays the same every session.
5. **Run all**. Wait for the cell that prints `Both models ready` (10–15 minutes the first time).
6. Copy the printed lines into the project's `.env`, replacing the old `LLM_*` / `VLM_*` lines:
   ```
   LLM_BASE_URL=https://....trycloudflare.com/v1
   LLM_MODEL=qwen3-14b
   LLM_API_KEY=...
   VLM_BASE_URL=https://....trycloudflare.com/v1
   VLM_MODEL=qwen2.5-vl-7b
   ```
7. Restart the API and the worker. The project page shows the models as online.
8. In the app: **Re-analyze images** (better photo readings), then **Read files**, then
   **Write documents** again.

Keep the notebook tab open while you work. The tunnel URLs change every session, so repeat
step 6 each time. When you're done, stop the session to save GPU quota.

## If something fails

- **A server stopped:** the cell prints the end of `/kaggle/working/vllm_<name>.log`. Out of
  memory → lower `MAX_LEN_TEXT` to `8192` in the first cell and run again.
- **"No GPU" / pip errors:** check step 3 (GPU T4 x2 and Internet on).
- **"No matching distribution found for vllm==0.9.2":** that is the old notebook. Kaggle now
  runs Python 3.13, so the current notebook installs vLLM into its own Python 3.12 environment
  with `uv`. Import the latest `hw-doc-agent-models.ipynb` again.
- **The app keeps "waiting for LLM":** the `.env` URL must end in `/v1`, and the API and worker
  must be restarted after editing `.env`.
