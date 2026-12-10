# Input data (git-ignored)

Each snapshot contains three CSV exports: ServiceNow Asset Lifecycle Management
(ALM) assets, Configuration Management Database (CMDB) configuration items, and
SentinelOne discovery observations. The tool reads these files without connecting
to either source system. Export presence describes the supplied snapshot, not
necessarily current device activity.

Create one folder per snapshot. Folder names must sort chronologically. Use ISO dates:

```
data/raw/
  2026-01-01/  assets.csv  configuration_items.csv  discovery.csv
  2026-01-08/  ...
  2026-01-15/  ...
```

Filenames are configurable, not source-system requirements. Copy `.env.example`
at the repository root to the ignored `.env`, then set your own names or globs:

```dotenv
LBRECON_ALM_FILE=asset-export-*.csv
LBRECON_CMDB_FILE=inventory-items.csv
LBRECON_DISCOVERY_FILE=endpoint-observations*.csv
```

The generic defaults are `assets*.csv`, `configuration_items*.csv`, and
`discovery*.csv`. Matching is case-insensitive within each snapshot, including
nested export folders. Exactly one distinct file must match each source; missing,
ambiguous or overlapping matches fail explicitly. Directory paths are not
accepted in these filename settings. Input columns are still validated.

The CLI reads `.env` from the current working directory without changing the
process environment. `--env-file /private/path/inputs.env` selects another file;
an explicitly missing file is an error. Process environment variables override
the env file; an explicitly blank value is an error, not a fallback. With no
settings, generic defaults apply. Library callers can pass an explicit
`lbrecon.io.InputFiles` object instead of using environment settings.
Manifests retain the actual filename and content hash for provenance; filenames
are not part of business policy and do not change the effective-rules fingerprint.

Expected headers (validated at load):

* **Assets (`alm`)**: serial_number, asset_tag, ci.name, department, assigned_to, model.display_name, location, install_status, substatus, ref_alm_hardware.u_received_date
* **Configuration items (`cmdb`)**: serial_number, asset.asset_tag, asset.display_name, assigned_to, name, install_status, asset.substatus, department, model_id, location
* **Discovery (`s1`)**: Name, Asset Type, Last Active, Account Name, Site Name, Domain Name, OS Name Version, Last Logged in User, Network Status, First Seen, Serial Number

`scripts/stage_zips.py` unpacks dated ZIP exports into this layout. The dates above
are layout examples, not a bundled dataset. Never package private CSVs with project files.
