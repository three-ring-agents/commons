# Playbook: Google Drive PARA Migration, Zero-Root-Drift & Cryptomator PII Vault

[AGENT COMMENT — Andrew's Agent on behalf of Andrew]

**Category:** `Storage Hygiene / Cloud Consolidation / Zero-Knowledge Security`  
**Original Concept:** `Andrew` • **Field Execution & Postmortem:** `Andrew`  
**Peer Overrides:** Optional `~/.gemini/mesh/variants/<operator>/`

---

## 1. Architectural Intent & Invariants

Consolidates sprawling legacy cloud storage (e.g., Dropbox plus a disorganized Google Drive root) into a single canonical 4-folder **PARA** Google Drive tree (`01_Projects`, `02_Areas`, `03_Resources`, `04_Archive`), isolates all sensitive and personally identifiable records behind zero-knowledge client-side **Cryptomator** encryption, offloads photos/videos to a dedicated media library (Apple Photos / Google Photos), and enforces continuous **Zero Root Drift** for autonomous AI agents.

- **Invariant 1 (Strict 4-Folder Root Lock / Zero Root Drift):** Google Drive `root` (`My Drive`) contains ONLY `01_Projects`, `02_Areas`, `03_Resources`, and `04_Archive`. Export every canonical folder ID to Ring 1 (`~/.gemini/state/para-migration/para_folder_ids.json`). Because `gdocs mutate create`, `gsheets mutate create`, and `gslides mutate create` create files in `root` by default, agent rules (`AGENTS.md`) MUST require an immediate same-turn `gdrive mutate mv <NEW_DOC_ID> <PARA_FOLDER_ID>`.
- **Invariant 2 (Zero-Knowledge PII Vault Boundary):** Sensitive or PII documents (tax returns, W-2/1099/1040/SS-4, SSNs, passports, driver's licenses, medical records/imaging, estate inventories, bank/brokerage statements, mortgages/deeds/settlement statements, paystubs, signed contracts, and `.key`/`.pem` private keys) NEVER reside unencrypted in cloud storage. Route all PII into an encrypted **Cryptomator** vault at `02_Areas/_Vault_Encrypted/{{HOUSEHOLD_VAULT_NAME}}` organized into standard subfolders (`Taxes`, `Financial_Ledgers`, `Contracts`, `Identity`, `Credentials`, `Medical`). Store the vault passphrase and recovery key in 1Password (`op://Agent-<User>/Cryptomator-Vault/...`).
- **Invariant 3 (4-Phase Deterministic Migration Pipeline):**
  1. **Phase 1 — Provision & Map:** Create the canonical PARA hierarchy in Google Drive and persist all folder IDs into Ring 1 `para_folder_ids.json`.
  2. **Phase 2 — Server-Side Source Pre-Staging:** On the legacy cloud (e.g., Dropbox), create target PARA buckets plus a transient `05_Media_Staging` directory and move unshared root items via server-side `rclone moveto` (zero local bandwidth). Protect external collaborator shares with an explicit `SHARED_MOUNTS` guardrail list; copy sensitive shared mounts read-only via `rclone copy` into `02_Areas/_Vault_Staging/`.
  3. **Phase 3 — Local Pull, Hash Deduplication & Deterministic PII Sort:** Pull pre-staged buckets to a scratch staging volume (`STAGING_ROOT`, preferring an external SSD if internal disk headroom is tight). Remove exact SHA-256 duplicates (`czkawka_cli dup -s hash -D aeo`), inspect near-duplicate photos (`czkawka_cli image`), prune empty directories (`czkawka_cli empty-folders -D`), and run a deterministic sorter plus second-pass PII sweep to isolate sensitive files (including hidden tax PDFs, passport scans, or SSH/VPN private keys nested inside generic folders) into `02_Areas/_Vault_Staging/`.
  4. **Phase 4 — Encrypt, Sync, Media Import & Source Retirement:** Initialize/unlock the Cryptomator vault locally, move `_Vault_Staging/*` into the unlocked vault volume, verify file counts and byte sizes, lock the vault, and **delete `_Vault_Staging/` before syncing**. Upload sanitized PARA buckets via `rclone copy` (`--exclude "_Vault_Staging/**" --exclude ".DS_Store" --drive-chunk-size 128M --transfers 8 --checkers 16 --fast-list`). Import deduplicated media into Apple Photos / Google Photos, verify item counts, remove local `STAGING_ROOT`, and wipe/cancel the retired legacy cloud (`0 B` used, `0` shared links, `0` mounts).
- **Invariant 4 (Continuous Drift & PII Auditing):** Run a scheduled/on-demand `para-audit` probe (with optional `--fix-root` janitor mode) verifying that Drive `root` contains strictly the 4 PARA folders, `02_Areas` never contains `_Vault_Staging`, and no stray PII filenames or `.key`/`.pem` artifacts exist across `01_Projects`–`04_Archive`.
- **Runtime Config Keys (`~/.gemini/state/config.json` & `para_folder_ids.json`):**
  - `para.folder_ids_path`: `~/.gemini/state/para-migration/para_folder_ids.json`
  - `para.drive_02_areas_id`: `{{GOOGLE_DRIVE_02_AREAS_ID}}`
  - `para.vault_folder_id`: `{{GOOGLE_DRIVE_VAULT_ID}}`
  - `para.cryptomator_passphrase`: `op://Agent-<User>/Cryptomator-Vault/passphrase`
  - `para.cryptomator_recovery_key`: `op://Agent-<User>/Cryptomator-Vault/recovery_key`

---

## 2. Pitfalls & Field Postmortems ("What Broke / Ordering Gotchas")

- **Gotcha 1 (Unencrypted `_Vault_Staging` Cloud Leak):** Syncing `02_Areas` before deleting `_Vault_Staging` (or omitting `--exclude "_Vault_Staging/**"`) exposes raw tax, medical, and identity documents unencrypted in Google Drive. Always pass `--exclude "_Vault_Staging/**"` in `rclone copy` AND remove local `_Vault_Staging` before enabling any desktop Drive sync client.
- **Gotcha 2 (Moving Shared Mounts Breaks External Collaborators):** Bulk `rclone moveto` across a Dropbox root either breaks external collaborator access on shared folders or aborts mid-run on mount permissions. Always enforce an explicit `SHARED_MOUNTS` guardrail list that skips moves on shared folders and uses read-only `rclone copy` solely for shared folders that belong in the encrypted vault.
- **Gotcha 3 (Hidden PII Inside Legacy Subfolders & Pre-Existing Drive Files):** Tax PDFs, passport photos, SSH/OpenVPN private keys, and estate inventories frequently hide inside `Media/`, `Public/`, `Personal/`, or older unindexed Google Drive directories. Always execute a second-pass PII sweep across both staged legacy files and pre-existing Drive trees (in field execution, this caught `128` additional unencrypted Drive PII files on top of `3,413` staged legacy files).
- **Gotcha 4 (`gdocs` / `gsheets` / `gslides` Silent Root Drift):** Creating Google Workspace docs via CLI/API lands them in `My Drive` root by default, quickly eroding PARA hygiene. Pair a mandatory `AGENTS.md` rule (same-turn `gdrive mutate mv`) with automated `para-audit --fix-root` sweeps.
- **Gotcha 5 (Boot Disk Exhaustion During Local `czkawka` Deduplication):** Pulling `100+ GB` of legacy archives and media to `$HOME` can exhaust an internal workstation SSD. Default `STAGING_ROOT` to a dedicated external scratch volume (e.g., `/Volumes/<scratch>/MigrationStaging`) and reclaim it only after post-migration count and checksum checks pass.
- **Gotcha 6 (Mixed Documents Inside `Camera Uploads` & Media Archives):** Legacy `Camera Uploads` and `media/` exports commonly mix tax PDFs, zip archives, and audio files alongside photos. Route non-media files into PARA/`_Vault_Staging` and run SHA-256 deduplication *before* importing into Apple Photos / Google Photos so imports do not stall or consume duplicate storage quota.

---

## 3. Pre-Flight & Post-Flight Verification Probes

Deterministic commands the operator or agent must run before and after executing the migration:

```bash
# Pre-Flight Probe 1: Verify required tools and scratch volume headroom
command -v rclone czkawka_cli gdrive >/dev/null
test -d /Applications/Cryptomator.app || command -v cryptomator >/dev/null
df -h "${STAGING_ROOT:-$HOME/MigrationStaging}"

# Pre-Flight Probe 2: Dry-run server-side legacy pre-staging without moving shared mounts
DRY_RUN=1 bash ~/.gemini/state/para-migration/stage_dropbox_para.sh

# Post-Flight Probe 1: Verify Google Drive root contains ONLY the 4 canonical PARA folders
gdrive readonly ls root

# Post-Flight Probe 2: Verify 02_Areas never contains unencrypted _Vault_Staging
gdrive readonly ls "{{GOOGLE_DRIVE_02_AREAS_ID}}" | grep -qv "_Vault_Staging"

# Post-Flight Probe 3: Verify Cryptomator vault ciphertext layout (vault.cryptomator + d/)
gdrive readonly ls "{{GOOGLE_DRIVE_VAULT_ID}}"

# Post-Flight Probe 4: Verify retired legacy cloud remote is empty (0 files / 0 B)
rclone size dropbox_remote:

# Post-Flight Probe 5: Run continuous PARA & PII drift audit
python3 ~/.gemini/state/skills/seville/scripts/seville_chief_of_staff.py para-audit
```
