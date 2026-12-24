# ADR-0010: A local review workspace with an append-only decision log

- Status: accepted
- Date: 2026-12-24

## Context

Uncertain fields were listed but nobody could settle them. A reviewer needs to
see where a value comes from, and ADR-0005 asks for a history that is never
overwritten.

## Decision

- Keep what the extractor proposed untouched. Each decision adds one row with the
  whole state of the field and a revision number. Undo is a decision too.
- A decision names the revision it was made on. If the field changed since, it is
  refused, and a unique constraint protects against two writes at once.
- Decisions on one document are recorded all together or not at all.
- A corrected value goes through the same JSON Schema check as an extracted one
  and is linked to the document when the document says it. Otherwise the interface
  says that the value has no place in the document.
- Store the schema with the run, so that a later check uses the same rules.
- Show documents as a shell (overview) and values as trails (one document). It is
  plain JavaScript served by FastAPI: no build step and no request to another site.
- Until there is a login (SNL-506), listen on 127.0.0.1 only, refuse other host
  names, and refuse writes that come from another site.

## Consequences

- The database gains one table; version 1 databases open as they are.
- Runs stored before this change have no schema: they use the built-in one.
- Parsing the same PDF again does not replace a run that has decisions.
- The reviewer name comes from the computer account and is not proof of identity.
