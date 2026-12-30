# Google Colab Plugin Rules

- **Zero-touch Colab UX**: Never ask the user to manually open Colab or click Colab menus (such as Runtime → Change runtime type, Restart, Save, or Connect) when you can perform the action via `google-colab-mcp` or the built-in `browser` subagent. Only pause for the user if Google requires an interactive login, 2FA, or OAuth consent.
- Always establish an active Colab session (via `get_colab_connection_url` + the built-in `browser` subagent) before attempting to create, edit, or execute Colab notebook cells.
- Use `run_ephemeral_code` for one-off inspection/shell checks and `upload_file_to_colab` / `download_file_from_colab` / `import_notebook` / `export_notebook` for local↔Colab file and notebook transfers so the user's notebook stays clean.
- Prefer `%pip install -q` inside a Colab cell for runtime packages rather than modifying the user's local Python environment.
- When fixing an error in a Colab notebook, update the existing cell (`update_cell`) rather than appending duplicate broken cells.
- Never print or echo Colab Secret (`google.colab.userdata`) values in cell outputs or chat.
