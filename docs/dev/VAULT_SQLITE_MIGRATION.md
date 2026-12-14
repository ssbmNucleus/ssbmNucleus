# Local Vault storage and SQLite migration

`core/metadata.py` is the read/write API. Its default path selects the
configured backend. Passing `path=` explicitly selects that JSON file, as
used by separate catalogs. Use `metadata_transaction()` for a complete
read-modify-write and keep asset publication in the owning operation.
Existing unreadable metadata raises `MetadataReadError`. A missing store
returns the caller's default.

## Storage and ordering

The checked-out backend defaults to JSON. Electron selects SQLite for
packaged builds with `NUCLEUS_VAULT_DB=1`. The database is `vault.db` under
the selected Vault root. `NUCLEUS_VAULT_DUAL_WRITE=0` disables the JSON mirror
that normally follows each SQLite save. Mirror failures are logged after the
database commit, so verify its freshness before rolling back.

`core/vault/__init__.py` defines the schema and stores each list item as a
JSON row with a sequence key and explicit sort order. The `__skeleton__`
record retains the rest of the source blob, including unknown fields and
whether a list key existed. Reassembly uses one read snapshot. The database
runs in WAL mode and publishes the replacement blob in one write transaction.
Reorder routes resolve visible items to their identities to handle disk-only
entries and preserve positions.

## Migration and recovery

At startup, `app.py` calls `ensure_migrated()` when SQLite is selected and
falls back to JSON for the session if that call raises. Migration backs up
existing `metadata.json` to a timestamped sibling and checks the rebuilt
database against the source blob, including order. An initialized DB is
reused on later launches. `export_db_to_json()` materializes the catalog as
JSON. Setting `NUCLEUS_VAULT_DB=0` selects JSON, so make sure the mirror or
export contains the current data first.

The [Vault backup endpoints](API_REFERENCE.md#vault-backup-blueprint) export
portable metadata. Restore and data-root relocation have separate ownership
and recovery rules. [Data-root relocation](STORAGE_LOCATION.md)

## Tests

`test_metadata_dal.py`, `test_vault_db_roundtrip.py` and
`test_vault_dual_write.py` cover selection, round trip and the rollback mirror.
`test_vault_dal_bypasses.py` checks consumers of the catalog. The historical
migration inventory and phased plan are in this file at `8f7622e2c`.
