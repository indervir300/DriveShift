# Contributing to DriveShift

Thanks for helping! DriveShift moves user data, so correctness and safety come first.

## Add a program to the catalog (no code needed)

Edit `src/driveshift/data/catalog.json` and add an entry:

```json
{
  "id": "my-tool-cache",
  "name": "My Tool cache",
  "category": "javascript",
  "paths": ["%LOCALAPPDATA%\\MyTool\\Cache", "%USERPROFILE%\\.mytool\\*\\cache"],
  "processes": ["mytool", "mytool-daemon"],
  "risk": "low",
  "description": "Downloaded packages of My Tool.",
  "tip": "Alternative: set MYTOOL_CACHE_DIR.",
  "clean": {"safe": true, "note": "Packages are downloaded again when needed."}
}
```

Field guide (the full schema is in `src/driveshift/data/catalog.schema.json`):

| Field | Meaning |
|---|---|
| `id` | Stable, unique, lowercase-with-dashes. Never rename an existing id (history refers to it). |
| `paths` | One or more folders. `%VAR%` environment variables and `*`/`?` wildcards are supported. |
| `processes` | Executable names **without** `.exe` that must not run during a move. Wildcards are fine (`UnrealEditor*`). |
| `risk` | `low`: a cache, nothing breaks. `medium`: tools or SDKs, read the notes. `high`: VM disks and similar. |
| `move` | Set to `false` for folders that must never be relocated (for example Temp). |
| `admin` | `true` if the folder needs administrator rights (ProgramData, Windows). |
| `clean.safe` | `true` **only** if the owning program rebuilds or redownloads everything by itself. |

Please test an entry on your own machine before opening a PR: run `python -m driveshift scan` and check that the
folder appears with a plausible size.

You can also test without editing the built-in file: put a JSON file with the same structure in
`%LOCALAPPDATA%\DriveShift\catalog.d\`. Entries there are merged with the built-in catalog and override entries
with the same id.

## Code changes

```powershell
python -m venv .venv
.\.venv\Scripts\pip install -r requirements-dev.txt
$env:PYTHONPATH = "src"
.\.venv\Scripts\python -m pytest -q
```

- `core/` must not import Qt. The GUI, the CLI and the elevated helper all share it.
- Every operation that changes the disk lives in `core/jobs.py` and must be reversible up to its final step, and
  roll back on failure or cancel.
- Never follow junctions or symlinks when deleting or measuring (use `fsutil.delete_tree` / `folder_size`).
- New safety rules go in `core/safety.py`, together with a test in `tests/test_core.py`.
- Tests only use throw-away folders: pytest's temp dir and `<second drive>\DriveShiftTest`. Never point tests at
  real user data.
- Keep the UI responsive: anything that touches the disk runs in a worker (`ui/workers.py`).

## Reporting bugs

Please include your Windows version, what you moved (source and target drive types), and the relevant lines of
`%LOCALAPPDATA%\DriveShift\history.jsonl`. Check them for personal paths before posting.

## Code of conduct

Be kind and constructive. Assume good intent.
