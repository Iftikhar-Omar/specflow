<!--
File: README.md
Directory: field-tests/
Index of field-test reports against SpecFlow, kept beside the pristine source they test.
-->

# Field tests

Reports from running SpecFlow against real projects. They record defects to fix
**upstream** in this repository. The source at the repository root is SpecFlow
Reference v0.9 exactly as shipped (see the first commit); fixes should land as
separate, reviewed commits so each one can be traced to a finding here.

| Report | Date | Platform | Target | Findings |
| --- | --- | --- | --- | --- |
| [2026-11-lifeos-windows/FINDINGS.md](2026-11-lifeos-windows/FINDINGS.md) | 2026-11 | Windows 11, Python 3.13.7, Git 2.51.1 | LifeOS (private, policy-governed) | 42 entries, F-01 … F-38 |

## Provenance

- `FINDINGS.md` is the owner's document, copied byte-for-byte. Do not edit it here;
  add follow-ups as new files.
- It names the archive SHA-256 `03bb2ed5…3231`. The archive imported in the first
  commit has that same hash, and all 41 `SOURCE-MANIFEST.json` hashes matched at
  import, so the report and this source describe the same code.
- The report links to an `evidence/` folder (suite outputs, gate JSON, the Qoder
  experiment). That folder was **not** included in the upload, so those links are
  broken until it is added at `2026-11-lifeos-windows/evidence/`.
- The LifeOS fork (`SpecFlow-LifeOS`) that contains the fixes was not uploaded
  either. The "Fork action" lines describe its fixes; none of them are in this
  repository yet.
