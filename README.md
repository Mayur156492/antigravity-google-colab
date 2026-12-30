# Google Colab Plugin for Antigravity

Full end-to-end Google Colab control directly from Antigravity — built on Google's official [`colab-mcp`](https://github.com/googlecolab/colab-mcp) server plus an enhanced MCP bridge and built-in browser automation so you never have to leave chat to use Colab.

## Install

```bash
agy plugin install https://github.com/Mayur156492/antigravity-google-colab
```

### Prerequisites
- **Git** and **[`uv`](https://docs.astral.sh/uv/)** (`pip install uv`) on your `PATH` (`uv` automatically manages Python 3.13 and `googlecolab/colab-mcp` on first run).
- Signed into [Google Colab](https://colab.research.google.com/) in Antigravity's built-in browser.

## What You Can Do From Chat

- **Zero-Touch Connection & Existing Notebooks (`get_colab_connection_url`)**: Auto-connects via Antigravity's built-in browser to a fresh notebook or any existing Google Drive or GitHub `.ipynb` URL.
- **Hardware & Runtime Control**: Switch between `CPU`, `T4`, `L4`, `A100`, `G4` GPUs, and `v5e-1` / `v6e-1` TPUs (plus High-RAM), interrupt execution, restart sessions, or factory-reset runtimes without clicking Colab menus.
- **Full Notebook Authoring & Execution**: Create, edit, reorder, delete, inspect, and execute Python, R, Julia, bash, and Markdown cells (`add_code_cell`, `add_text_cell`, `update_cell`, `move_cell`, `delete_cell`, `get_cells`, `run_code_cell`).
- **Clean Ephemeral Execution (`run_ephemeral_code`)**: Run one-off shell/Python checks in a temporary cell that automatically removes itself so your notebook stays clean.
- **Local ↔ Colab File Transfer**: Browse Colab storage (`list_colab_files`), upload local scripts/datasets (`upload_file_to_colab`), and download checkpoints, CSVs, or plots (`download_file_from_colab`) with gzip compression and SHA-256 verification.
- **Local ↔ Colab Notebook Sync**: Import local `.ipynb` files into Colab (`import_notebook`) and export Colab notebooks to `.ipynb` (with outputs) or `.py` (`export_notebook`).
- **Google Drive & Secrets**: Mount `/content/drive` and use `google.colab.userdata` secrets safely without printing secret values.

## Example Prompts

- *"Connect to Google Colab, switch to a T4 GPU, and verify CUDA is working"*
- *"Upload `train.py` and `dataset.csv` to `/content` and run training on an A100"*
- *"Open `https://github.com/owner/repo/blob/main/demo.ipynb` in Colab and run all cells"*
- *"Export this Colab notebook to `./experiment.ipynb`"*

## License

MIT — see [LICENSE](./LICENSE). Built on top of [`googlecolab/colab-mcp`](https://github.com/googlecolab/colab-mcp) (Apache-2.0).
