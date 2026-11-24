# Contributing

Small, independently useful improvements are welcome. No community support or response time is promised by this initial source package.

## Run locally

Use Python 3.11+ and Git. Run the controller suite with `python -m unittest discover -s tests -v`, then `python launch_demo.py` for a disposable interactive trial. Optional browser coverage is described in the README.

## Good first contributions

- Reproduce and fix a platform-specific issue with a test.
- Improve error messages or keyboard/accessibility behavior.
- Add a diff protocol while preserving preimage and scope checks.
- Add a provider adapter with fake-provider tests, timeout handling, usage reporting, and spending admission.
- Improve interrupted-operation reconciliation with explicit crash-point tests.

Use `docs/ROADMAP.md` for other candidate work. Do not turn every contribution into a platform redesign.

## A useful issue

Include the version, OS, Python/Git versions, expected result, observed result, and a minimal sanitized reproduction. Never post credentials, customer data, private source, full model packets, or unredacted local paths. Say whether an accepted checkout changed and whether the issue concerns a disposable candidate.

## A useful change

Explain the problem, resulting behavior, validation, and limitations. Add a regression test for meaningful behavioral fixes. Check that failed candidates leave accepted source alone, stale revisions are rejected, and task authority is not broadened by model output.

If adding a dependency, explain the concrete benefit and operational cost. Optional development tooling is fine; keep the local runtime simple. Do not add paid calls, network uploads, telemetry, deployment, or destructive cleanup as hidden side effects.

New features must be labeled implemented only when the actual execution path exists and relevant tests ran. A function name, import, schema field, or documentation claim is not evidence of enforcement.

## License

Contributions to an MIT-licensed published fork should be submitted under its stated contribution terms. The initial package contains an MIT license prepared for the owner's publication decision. No contributor agreement or automated release process has been established.
