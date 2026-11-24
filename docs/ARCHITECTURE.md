# Architecture — 0.4

> **Current state:** see `docs/CURRENT-STATE.md` (0.9). Version sections below are history.


## Components

| Component | Responsibility |
| --- | --- |
| studio.py | Local HTTP/UI, task ledger, dispatch, isolated verification, review/acceptance, readable history |
| protocol.py | Complete JSON and structured-file reply parsing |
| storage.py | Registered candidate ownership, cleanup previews, recovery copies, scoped execution/results |
| Git | Exact source objects, candidate worktrees, commits, local integration |
| SQLite | Tasks, candidate registry, events, settings, readable-history metadata |

Model output proposes content. It cannot choose check commands, certify itself, or broaden path scope. The coordinator validates task/base/revision/preimages and applies changes in a separate worktree. Checks must leave the staged candidate and tracked working files unchanged. Acceptance verifies the candidate commit/tree and current accepted base.

SQLite transactions and instance locking coordinate participating controller operations. Git and the ledger are not one atomic transaction. Interrupted verification/acceptance is marked BLOCKED for inspection. The tool does not lock every external editor or compiler.

## Source history

Readable exports read committed Git blobs. They record hashes, modes, scope, and omissions. Whole-project and module latest pointers are separate. Copying a version creates a new folder, never an in-place active-source restore. Readable copies may be disabled without disabling Git.

The visible sibling archive contains versions, recovered versions, and candidate-recovery copies. Its latest source folders contain no old versions or build caches. Source history is not runtime-data backup or arbitrary version-mixing compatibility.

## Cleanup boundary

Every generated candidate is registered before worktree creation. Legacy task candidates are adopted additively during startup. Unknown directories remain unknown and are preserved. Normal pruning excludes active/blocked candidates and honors Git locks/refusals.

Automatic removal is restricted to clean accepted work whose commit is integrated. Manual removal uses a single-use 120-second plan tied to exact paths and inventory fingerprints. Candidate fingerprints hash file bytes; cache inventories use metadata to avoid reading gigabytes of regenerable artifacts. The user must stop external writers.

Eligible retained candidate source is copied with hashes into a separate recovery folder before force-removal. Git failure is final; no filesystem-delete fallback exists. Cache deletion is restricted to the reviewed direct .factory/build-cache root. Results distinguish successes, failures, apparent removal, retained copies, and observed free space.

Filesystem races with uncooperative external writers are outside the supported workflow. This is not a hostile-code sandbox. A failed candidate can still execute code with local user privileges.

## Extension seams

Provider adapters should accept immutable task packets and return validated replies plus usage metadata. They should not mutate source or acceptance state. A future patch protocol should retain preimage/scope validation and isolated checks. A future scheduler needs durable claims and integration policy before adding concurrent implementation.

Recovery/retention improvements should preserve readable access and exact ownership. Do not replace a useful founder action with documentation alone, and do not bypass an uncertain state through forced deletion.
