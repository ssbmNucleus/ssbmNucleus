# tools/native_rig — FOBJ track reader (dev only)

Nothing here ships in the installer, and the app never imports it.

| Module | What it does |
|---|---|
| `fobj_reader.py` | The Watch Lite audit's import of the [fighter-port FOBJ reader](../fighterport/fighter_port/compat/fobj_reader.py) |

Importing the package puts `app/backend` on `sys.path` (the readers use `vault.echo`).

The fighter-rig readers that used to sit beside it (rig inventory, movement ownership, the rig preflight)
are maintained in `tools/fighterport/fighter_port/compat/`, where the fighter-port engine loads them.
