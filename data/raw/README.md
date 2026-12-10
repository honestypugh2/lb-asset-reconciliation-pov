# Input data (git-ignored)

Create one folder per snapshot. Folder names must sort chronologically. Use ISO dates:

```
data/raw/
  2026-11-09/  alm_asset*.csv  cmdb_ci*.csv  S1_last_logged*.csv
  2026-11-12/  ...
  2026-11-17/  ...
```

File names are matched by prefix (`alm_asset`, `cmdb_ci`, `S1_last_logged`), so
`alm_asset_11.12.2026.csv` and `alm_asset.csv` both work.

Expected headers (validated at load):

* **alm_asset**: serial_number, asset_tag, ci.name, department, assigned_to, model.display_name, location, install_status, substatus, ref_alm_hardware.u_received_date
* **cmdb_ci**: serial_number, asset.asset_tag, asset.display_name, assigned_to, name, install_status, asset.substatus, department, model_id, location
* **S1_last_logged**: Name, Asset Type, Last Active, Account Name, Site Name, Domain Name, OS Name Version, Last Logged in User, Network Status, First Seen, Serial Number

`scripts/stage_zips.py` unpacks dated ZIP exports into this layout. The dates above
are layout examples, not a bundled dataset. Never package private CSVs with project files.
