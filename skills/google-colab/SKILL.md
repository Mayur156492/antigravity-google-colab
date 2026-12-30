---
name: google-colab
description: Full end-to-end Google Colab control from Antigravity via `google-colab-mcp` and the built-in browser. Use whenever the user wants to run code on Colab GPUs/TPUs, switch hardware accelerators, manage notebooks (new, Drive, GitHub, import/export .ipynb/.py), upload/download files, mount Google Drive, manage Colab secrets, inspect plots, or control runtimes—without requiring the user to touch the Colab UI.
---

# Google Colab (Full Zero-Touch Control)

Handle **everything** the user can do on Google Colab directly from Antigravity by combining:
1. **`google-colab-mcp`** (the enhanced MCP bridge) for cells, code execution, ephemeral shell/inspection commands, local↔Colab file transfer, and `.ipynb`/`.py` import/export.
2. **The built-in `browser` subagent** for Colab UI actions that have no MCP API (auto-connecting, switching GPU/TPU/High-RAM runtimes, restarting/interrupting/deleting runtimes, renaming/saving notebooks to Drive or GitHub, and authorizing Google Drive mounts or Colab Secrets).

> **Zero-Touch Principle:** Never tell the user to go click menus or buttons in Google Colab when you can do it via `google-colab-mcp` or the built-in `browser` subagent. Only pause for the user if Google requires an interactive sign-in, 2FA, or explicit OAuth consent that cannot be completed automatically.

---

## 1. Auto-Connect & Open Any Notebook

Before running any Colab operation:
1. Call `get_colab_connection_url` (optionally passing `notebook_url` for an existing Google Drive Colab URL or GitHub `.ipynb` URL).
2. If `"connected": true` and no different notebook was requested, proceed immediately.
3. If `"connected": false` (or the user asked to open a specific Drive/GitHub notebook):
   - Delegate to the `browser` subagent (`Model: "flash"`) to open the returned `url` in the built-in browser and click **Connect** on the local MCP server dialog, keeping the tab open.
   - Call `get_colab_connection_url` once more to verify `"connected": true` and refresh the MCP tool list.

## 2. Hardware & Runtime Control (GPU / TPU / High-RAM / Restart / Interrupt)

Use the `browser` subagent on the active Colab tab for any **Runtime** menu action:
- **Switch accelerator (CPU / T4 / L4 / A100 / G4 / v5e-1 / v6e-1 TPU) or High-RAM**:
  Open **Runtime → Change runtime type**, select the requested accelerator (and High-RAM if asked), confirm any disconnect prompt, click **Save**, and wait for the runtime to reconnect. Then verify with `run_ephemeral_code` (e.g., `nvidia-smi` / `torch.cuda.is_available()`).
- **Interrupt execution**: **Runtime → Interrupt execution**.
- **Restart session / Restart and run all**: **Runtime → Restart session** (or **Restart session and run all**).
- **Disconnect and delete runtime (factory reset)**: **Runtime → Disconnect and delete runtime**.

## 3. Code Execution, Packages & Ephemeral Commands

- **Permanent notebook work**: Use `add_text_cell`, `add_code_cell`, `update_cell`, `move_cell`, `delete_cell`, `get_cells`, and `run_code_cell`.
- **Clean one-off operations** (checking GPU/RAM/disk, listing files, quick shell commands, checking package versions): Use **`run_ephemeral_code`** so temporary utility cells don't clutter the user's notebook.
- **Install dependencies**: Run `%pip install -q <packages>` (or `!apt-get -qq install -y <pkg>`) inside Colab—never modify the user's local Python environment for Colab workloads.
- **Iterate cleanly**: When a cell errors, fix it in place with `update_cell` and re-run rather than appending duplicate broken cells.

## 4. Files, Datasets, Artifacts & Plots

- **Browse Colab filesystem**: Call `list_colab_files(directory="/content")`.
- **Upload local files to Colab**: Call `upload_file_to_colab(local_path, remote_path)` (gzip-compressed, chunked, SHA-256 verified).
- **Download outputs/models/plots from Colab**: Call `download_file_from_colab(remote_path, local_path)`.
  - For charts/images generated in Colab, save them (e.g. `plt.savefig('/content/plot.png', dpi=150, bbox_inches='tight')`), download them to the scratch/artifact directory, and inspect or present them directly to the user!
- **Large datasets (hundreds of MB / GBs)**: Download directly inside the Colab VM via `!curl`, `!wget`, `gdown`, `huggingface-cli`, or `kaggle`, or mount Google Drive.

## 5. Notebook Sync (Local ↔ Colab ↔ Drive / GitHub)

- **Load a local `.ipynb` into Colab**: Call `import_notebook(local_path, clear_existing=...)`.
- **Save/export the Colab notebook locally**: Call `export_notebook(local_path, include_outputs=True)` — supports both `.ipynb` and `.py` (percent-format cells).
- **Rename or Save to Google Drive / GitHub**: Use the `browser` subagent on the active Colab tab (**File → Save a copy in Drive**, **File → Save a copy in GitHub**, or edit the notebook title in the header).

## 6. Google Drive & Colab Secrets

- **Mount Google Drive**: Run `from google.colab import drive; drive.mount('/content/drive')`. If Colab displays an authorization modal in the built-in browser, use the `browser` subagent to confirm it (or pause for user consent if Google requires account/OAuth approval).
- **Colab Secrets (`userdata`)**: Read secrets in notebook code via `from google.colab import userdata; val = userdata.get('MY_KEY')`. Never print or echo secret values in cell outputs or chat. If the user asks to add or toggle notebook access for a secret, use the `browser` subagent to open the Secrets (key icon) sidebar.

## 7. Troubleshooting

- **Disconnected / stale session**: Call `get_colab_connection_url` and re-open the URL in the built-in browser via the `browser` subagent.
- **MCP server failed to start**: Ensure `uv` is installed (`pip install uv`) and on `PATH`.
