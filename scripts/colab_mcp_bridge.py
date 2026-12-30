"""Enhanced Google Colab MCP bridge built on googlecolab/colab-mcp.

Adds zero-friction tools on top of the official Colab MCP server so Antigravity
can handle the full Colab workflow from chat without manual UI interaction:
- get_colab_connection_url: returns the MCP proxy URL for a new or existing Drive/GitHub notebook
- run_ephemeral_code: runs code in a temporary cell and removes it afterward
- list_colab_files: lists files in the Colab runtime
- upload_file_to_colab / download_file_from_colab: compressed chunked file transfer
- export_notebook / import_notebook: sync Colab notebooks with local .ipynb / .py files
"""

import asyncio
import base64
import gzip
import hashlib
import json
import logging
import os
import re
import sys
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from fastmcp import FastMCP
from fastmcp.dependencies import CurrentContext
from fastmcp.server.context import Context
from fastmcp.server.middleware.tool_injection import ToolInjectionMiddleware
from fastmcp.tools.tool import Tool

from colab_mcp import init_logger, parse_args
from colab_mcp.session import (
    ColabSessionProxy,
    FE_CONNECTED_KEY,
    PROXY_PORT_KEY,
    PROXY_TOKEN_KEY,
)
from colab_mcp.websocket_server import COLAB, SCRATCH_PATH

# Chunk size for base64-encoded gzipped payloads per cell execution (~180 KB raw b64)
TRANSFER_CHUNK_CHARS = 180_000


def _normalize_colab_url(notebook_url: str) -> str:
    """Normalize a Colab or GitHub notebook URL to a Colab URL without fragment."""
    url = (notebook_url or "").strip()
    if not url:
        return f"{COLAB}{SCRATCH_PATH}"

    # Convert github.com/<owner>/<repo>/blob/<branch>/<path> to colab.research.google.com/github/...
    gh_match = re.match(
        r"^https?://github\.com/([^/]+/[^/]+/blob/.+)$", url, flags=re.IGNORECASE
    )
    if gh_match:
        url = f"{COLAB}/github/{gh_match.group(1)}"

    parts = urlsplit(url)
    # Strip existing fragment so we can attach mcpProxyToken & mcpProxyPort cleanly
    return urlunsplit((parts.scheme, parts.netloc, parts.path, parts.query, ""))


def _extract_tool_json(call_result: Any) -> Any:
    """Parse JSON text returned by a fastmcp Client.call_tool() result."""
    if hasattr(call_result, "structured_content") and call_result.structured_content:
        return call_result.structured_content
    content = getattr(call_result, "content", call_result)
    if isinstance(content, list):
        texts = [
            getattr(item, "text", str(item))
            for item in content
            if getattr(item, "text", None) is not None
        ]
        joined = "\n".join(texts).strip()
        if not joined:
            return {}
        try:
            return json.loads(joined)
        except json.JSONDecodeError:
            return {"raw": joined}
    if isinstance(content, str):
        try:
            return json.loads(content)
        except json.JSONDecodeError:
            return {"raw": content}
    return content


def _extract_stdout_and_errors(run_result: dict[str, Any]) -> tuple[str, list[str]]:
    outputs = run_result.get("outputs", []) if isinstance(run_result, dict) else []
    stdout_parts: list[str] = []
    errors: list[str] = []
    for out in outputs:
        otype = out.get("output_type")
        if otype == "stream":
            text = out.get("text", "")
            if isinstance(text, list):
                text = "".join(text)
            if out.get("name") == "stderr":
                errors.append(text)
            else:
                stdout_parts.append(text)
        elif otype == "error":
            ename = out.get("ename", "Error")
            evalue = out.get("evalue", "")
            errors.append(f"{ename}: {evalue}")
    return "".join(stdout_parts), errors


class ColabBridgeTools:
    """Stateful helper tools backed by the active ColabSessionProxy."""

    def __init__(self, session_mcp: ColabSessionProxy) -> None:
        self.session_mcp = session_mcp

    @property
    def _proxy_client(self):
        return self.session_mcp.middleware[0].proxy_client

    def _require_connected_client(self):
        pc = self._proxy_client
        if not pc.is_connected() or pc.proxy_mcp_client is None:
            raise RuntimeError(
                "Not connected to a Google Colab session. Call get_colab_connection_url "
                "and open the URL in the built-in browser first."
            )
        return pc.proxy_mcp_client

    async def _call_remote(self, tool_name: str, arguments: dict[str, Any]) -> Any:
        client = self._require_connected_client()
        result = await client.call_tool(tool_name, arguments)
        return _extract_tool_json(result)

    async def _run_ephemeral(self, code: str, language: str = "python") -> dict[str, Any]:
        cells_resp = await self._call_remote("get_cells", {"includeOutputs": False})
        cells = cells_resp.get("cells", []) if isinstance(cells_resp, dict) else []
        insert_idx = len(cells)

        add_resp = await self._call_remote(
            "add_code_cell",
            {"cellIndex": insert_idx, "language": language, "code": code},
        )
        cell_id = add_resp.get("newCellId")
        if not cell_id:
            raise RuntimeError(f"Failed to create ephemeral cell: {add_resp}")
        try:
            return await self._call_remote("run_code_cell", {"cellId": cell_id})
        finally:
            try:
                await self._call_remote("delete_cell", {"cellId": cell_id})
            except Exception as exc:
                logging.warning("Failed to delete ephemeral cell %s: %s", cell_id, exc)

    def build_tools(self) -> list[Tool]:
        async def get_colab_connection_url(
            notebook_url: str = "",
            ctx: Context = CurrentContext(),
        ) -> str:
            fe_connected = bool(ctx.get_state(FE_CONNECTED_KEY))
            token = ctx.get_state(PROXY_TOKEN_KEY)
            port = ctx.get_state(PROXY_PORT_KEY)
            base_url = _normalize_colab_url(notebook_url)
            url = f"{base_url}#mcpProxyToken={token}&mcpProxyPort={port}"
            return json.dumps(
                {
                    "connected": fe_connected,
                    "url": url,
                    "port": port,
                    "token": token,
                }
            )

        async def run_ephemeral_code(code: str, language: str = "python") -> str:
            res = await self._run_ephemeral(code, language=language)
            return json.dumps(res)

        async def list_colab_files(directory: str = "/content") -> str:
            code = f"""
import json, os
target = {directory!r}
if not os.path.exists(target):
    print(json.dumps({{"error": f"Path not found: {{target}}"}}))
elif os.path.isfile(target):
    st = os.stat(target)
    print(json.dumps({{"path": target, "entries": [{{"name": os.path.basename(target), "type": "file", "size": st.st_size}}]}}))
else:
    entries = []
    for name in sorted(os.listdir(target)):
        full = os.path.join(target, name)
        try:
            st = os.stat(full)
            entries.append({{
                "name": name,
                "type": "dir" if os.path.isdir(full) else "file",
                "size": st.st_size,
            }})
        except OSError as e:
            entries.append({{"name": name, "type": "unknown", "error": str(e)}})
    print(json.dumps({{"path": target, "entries": entries}}))
"""
            res = await self._run_ephemeral(code)
            stdout, errors = _extract_stdout_and_errors(res)
            if errors and not stdout.strip():
                return json.dumps({"error": "\n".join(errors)})
            return stdout.strip() or json.dumps(res)

        async def upload_file_to_colab(
            local_path: str,
            remote_path: str = "",
        ) -> str:
            src = Path(local_path).expanduser().resolve()
            if not src.is_file():
                return json.dumps({"error": f"Local file not found: {src}"})

            dest = remote_path.strip() if remote_path else f"/content/{src.name}"
            raw_bytes = src.read_bytes()
            sha256 = hashlib.sha256(raw_bytes).hexdigest()
            compressed_b64 = base64.b64encode(gzip.compress(raw_bytes)).decode("ascii")
            chunks = [
                compressed_b64[i : i + TRANSFER_CHUNK_CHARS]
                for i in range(0, len(compressed_b64), TRANSFER_CHUNK_CHARS)
            ] or [""]

            tmp_b64 = f"/tmp/_colab_mcp_upload_{sha256[:12]}.gz.b64"
            for idx, chunk in enumerate(chunks):
                mode = "w" if idx == 0 else "a"
                write_code = (
                    f"with open({tmp_b64!r}, {mode!r}, encoding='ascii') as _f:\n"
                    f"    _f.write({chunk!r})\n"
                )
                res = await self._run_ephemeral(write_code)
                _, errors = _extract_stdout_and_errors(res)
                if errors:
                    return json.dumps({"error": f"Chunk {idx} failed: {errors}"})

            finalize_code = f"""
import base64, gzip, hashlib, json, os
dest = {dest!r}
tmp = {tmp_b64!r}
os.makedirs(os.path.dirname(os.path.abspath(dest)), exist_ok=True)
with open(tmp, "r", encoding="ascii") as f:
    data = gzip.decompress(base64.b64decode(f.read()))
with open(dest, "wb") as f:
    f.write(data)
os.remove(tmp)
print(json.dumps({{
    "remote_path": dest,
    "size_bytes": len(data),
    "sha256": hashlib.sha256(data).hexdigest(),
}}))
"""
            res = await self._run_ephemeral(finalize_code)
            stdout, errors = _extract_stdout_and_errors(res)
            if errors and not stdout.strip():
                return json.dumps({"error": "\n".join(errors)})
            try:
                info = json.loads(stdout.strip())
            except json.JSONDecodeError:
                return json.dumps({"error": f"Unexpected output: {stdout}", "raw": res})
            info["local_path"] = str(src)
            info["verified"] = info.get("sha256") == sha256
            return json.dumps(info)

        async def download_file_from_colab(
            remote_path: str,
            local_path: str,
        ) -> str:
            prep_code = f"""
import base64, gzip, hashlib, json, os
src = {remote_path!r}
if not os.path.isfile(src):
    print(json.dumps({{"error": f"Remote file not found: {{src}}"}}))
else:
    with open(src, "rb") as f:
        raw = f.read()
    sha = hashlib.sha256(raw).hexdigest()
    b64 = base64.b64encode(gzip.compress(raw)).decode("ascii")
    tmp = f"/tmp/_colab_mcp_dl_{{sha[:12]}}.gz.b64"
    with open(tmp, "w", encoding="ascii") as f:
        f.write(b64)
    print(json.dumps({{"tmp": tmp, "total_chars": len(b64), "size_bytes": len(raw), "sha256": sha}}))
"""
            res = await self._run_ephemeral(prep_code)
            stdout, errors = _extract_stdout_and_errors(res)
            if errors and not stdout.strip():
                return json.dumps({"error": "\n".join(errors)})
            meta = json.loads(stdout.strip())
            if "error" in meta:
                return json.dumps(meta)

            tmp_path = meta["tmp"]
            total_chars = int(meta["total_chars"])
            expected_sha = meta["sha256"]
            chunks: list[str] = []

            try:
                for offset in range(0, total_chars, TRANSFER_CHUNK_CHARS):
                    read_code = (
                        f"with open({tmp_path!r}, 'r', encoding='ascii') as _f:\n"
                        f"    _f.seek({offset})\n"
                        f"    print(_f.read({TRANSFER_CHUNK_CHARS}), end='')\n"
                    )
                    chunk_res = await self._run_ephemeral(read_code)
                    c_out, c_err = _extract_stdout_and_errors(chunk_res)
                    if c_err and not c_out:
                        return json.dumps({"error": f"Download chunk failed: {c_err}"})
                    chunks.append(c_out)
            finally:
                try:
                    await self._run_ephemeral(
                        f"import os\nif os.path.exists({tmp_path!r}): os.remove({tmp_path!r})"
                    )
                except Exception:
                    pass

            data = gzip.decompress(base64.b64decode("".join(chunks)))
            actual_sha = hashlib.sha256(data).hexdigest()
            dest = Path(local_path).expanduser().resolve()
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)

            return json.dumps(
                {
                    "remote_path": remote_path,
                    "local_path": str(dest),
                    "size_bytes": len(data),
                    "sha256": actual_sha,
                    "verified": actual_sha == expected_sha,
                }
            )

        async def export_notebook(
            local_path: str,
            include_outputs: bool = True,
        ) -> str:
            cells_resp = await self._call_remote(
                "get_cells", {"includeOutputs": include_outputs}
            )
            cells = cells_resp.get("cells", []) if isinstance(cells_resp, dict) else []
            dest = Path(local_path).expanduser().resolve()
            dest.parent.mkdir(parents=True, exist_ok=True)

            if dest.suffix.lower() == ".py":
                lines: list[str] = []
                for cell in cells:
                    ctype = cell.get("cell_type", "code")
                    src = cell.get("source", [])
                    text = "".join(src) if isinstance(src, list) else str(src)
                    if ctype == "markdown":
                        lines.append("# %% [markdown]")
                        for ln in text.splitlines():
                            lines.append(f"# {ln}" if ln else "#")
                    else:
                        lines.append("# %%")
                        lines.append(text)
                    lines.append("")
                dest.write_text("\n".join(lines), encoding="utf-8")
            else:
                nb_cells = []
                for cell in cells:
                    ctype = cell.get("cell_type", "code")
                    src = cell.get("source", [])
                    entry: dict[str, Any] = {
                        "cell_type": ctype,
                        "metadata": {},
                        "source": src if isinstance(src, list) else [str(src)],
                    }
                    if cell.get("id"):
                        entry["id"] = cell["id"]
                    if ctype == "code":
                        entry["execution_count"] = cell.get("execution_count")
                        entry["outputs"] = cell.get("outputs", []) if include_outputs else []
                    nb_cells.append(entry)

                notebook = {
                    "nbformat": 4,
                    "nbformat_minor": 5,
                    "metadata": {
                        "kernelspec": {
                            "display_name": "Python 3",
                            "language": "python",
                            "name": "python3",
                        },
                        "language_info": {"name": "python"},
                    },
                    "cells": nb_cells,
                }
                dest.write_text(json.dumps(notebook, indent=2), encoding="utf-8")

            return json.dumps(
                {
                    "local_path": str(dest),
                    "cell_count": len(cells),
                    "format": "py" if dest.suffix.lower() == ".py" else "ipynb",
                }
            )

        async def import_notebook(
            local_path: str,
            clear_existing: bool = False,
        ) -> str:
            src = Path(local_path).expanduser().resolve()
            if not src.is_file():
                return json.dumps({"error": f"Local notebook not found: {src}"})

            nb = json.loads(src.read_text(encoding="utf-8"))
            nb_cells = nb.get("cells", [])

            if clear_existing:
                existing = await self._call_remote("get_cells", {"includeOutputs": False})
                for cell in existing.get("cells", []):
                    cid = cell.get("id")
                    if cid:
                        await self._call_remote("delete_cell", {"cellId": cid})

            existing_after = await self._call_remote("get_cells", {"includeOutputs": False})
            start_idx = len(existing_after.get("cells", []))

            added_ids: list[str] = []
            for offset, cell in enumerate(nb_cells):
                ctype = cell.get("cell_type", "code")
                raw_src = cell.get("source", "")
                text = "".join(raw_src) if isinstance(raw_src, list) else str(raw_src)
                idx = start_idx + offset
                if ctype == "markdown":
                    r = await self._call_remote(
                        "add_text_cell", {"cellIndex": idx, "content": text}
                    )
                else:
                    r = await self._call_remote(
                        "add_code_cell",
                        {"cellIndex": idx, "language": "python", "code": text},
                    )
                if r.get("newCellId"):
                    added_ids.append(r["newCellId"])

            return json.dumps(
                {
                    "local_path": str(src),
                    "imported_cells": len(added_ids),
                    "cell_ids": added_ids,
                }
            )

        return [
            Tool.from_function(
                fn=get_colab_connection_url,
                name="get_colab_connection_url",
                description=(
                    "Returns JSON with the Google Colab MCP proxy connection URL, port, token, "
                    "and current connection status without launching an external OS browser. "
                    "Optionally pass notebook_url (a Colab Drive URL or GitHub .ipynb URL) to "
                    "connect directly to that existing notebook."
                ),
            ),
            Tool.from_function(
                fn=run_ephemeral_code,
                name="run_ephemeral_code",
                description=(
                    "Executes code in the connected Colab runtime using a temporary cell and "
                    "automatically deletes the cell afterward so the notebook stays clean. "
                    "Ideal for shell commands, package installs, hardware/file checks, and quick queries."
                ),
            ),
            Tool.from_function(
                fn=list_colab_files,
                name="list_colab_files",
                description=(
                    "Lists files and directories inside the connected Colab runtime (default /content) "
                    "without adding permanent cells to the notebook."
                ),
            ),
            Tool.from_function(
                fn=upload_file_to_colab,
                name="upload_file_to_colab",
                description=(
                    "Uploads a local file directly into the connected Colab runtime (default /content/<name>) "
                    "using gzip-compressed chunked transfer with SHA-256 verification."
                ),
            ),
            Tool.from_function(
                fn=download_file_from_colab,
                name="download_file_from_colab",
                description=(
                    "Downloads a file from the connected Colab runtime to a local path "
                    "using gzip-compressed chunked transfer with SHA-256 verification."
                ),
            ),
            Tool.from_function(
                fn=export_notebook,
                name="export_notebook",
                description=(
                    "Exports the connected Colab notebook directly to a local .ipynb (with optional outputs) "
                    "or .py script file."
                ),
            ),
            Tool.from_function(
                fn=import_notebook,
                name="import_notebook",
                description=(
                    "Imports all markdown and code cells from a local .ipynb file into the connected "
                    "Colab notebook (optionally clearing existing cells first)."
                ),
            ),
        ]


async def main_async() -> None:
    args = parse_args(sys.argv[1:])
    init_logger(args.log)

    mcp = FastMCP(name="ColabMCP")
    session_mcp = None

    if args.enable_proxy:
        logging.info("enabling session proxy tools")
        session_mcp = ColabSessionProxy()
        await session_mcp.start_proxy_server()
        mcp.mount(session_mcp.proxy_server)
        for middleware in session_mcp.middleware:
            mcp.add_middleware(middleware)
        bridge_tools = ColabBridgeTools(session_mcp).build_tools()
        mcp.add_middleware(ToolInjectionMiddleware(tools=bridge_tools))

    try:
        await mcp.run_async()
    finally:
        if session_mcp is not None:
            await session_mcp.cleanup()


def main() -> None:
    asyncio.run(main_async())


if __name__ == "__main__":
    main()
