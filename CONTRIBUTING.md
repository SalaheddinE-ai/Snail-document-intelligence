# Contributing to Snail

Thanks for collaborating on Snail. We keep `main` reviewable and prefer small,
well-tested pull requests.

## Workflow

1. Create a short-lived branch from `main`, for example
   `feat/snl-103-pdf-parser` or `docs/architecture`.
2. Make the change with tests and documentation.
3. Run the checks below.
4. Open a pull request describing the problem, the change, the evidence (tests
   or benchmark results), and any limitations.
5. Wait for review and CI before merging. Avoid direct pushes to `main`.

## Development setup

Requires Python 3.11 or newer.

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -e ".[dev,api]"
```

Run checks:

```bash
ruff check src tests
mypy src
pytest -q
```

## Code conventions

- Keep domain contracts (`src/snail/domain/`) independent of parser, storage,
  and model-provider libraries.
- Put third-party integrations behind the adapter protocols in `parsers`,
  `extraction`, `storage`, or future provider modules.
- Preserve provenance: engine names/versions on blocks and fields, evidence
  spans on field values, stage records on runs.
- Treat documents and model output as untrusted. Never execute macros/scripts
  or silently accept a value without verifiable evidence.
- Keep secrets out of logs, fixtures, and error messages.
- Add tests for new behavior and failure paths; prefer deterministic fakes over
  live network calls in CI.

## Documentation and decisions

- Update `README.md` for user-visible changes.
- Update `docs/architecture.md` or `docs/technical-choices.md` when boundaries,
  data flow, or dependencies change.
- Add an ADR in `docs/adr/` for durable architecture decisions.
- Map backlog items from `docs/backlog.md` (SNL-xxx) in PR titles/descriptions.

## Data and licensing

- Commit only synthetic or properly licensed fixtures. Do not upload customer,
  personal, or confidential documents.
- Before adding a dependency, verify its license compatibility with MIT and
  document the reason. Parser engines especially need a license check.
- Follow `.env.example` for local settings; never commit `.env`, keys, or
  generated local data (`.snail/`).
