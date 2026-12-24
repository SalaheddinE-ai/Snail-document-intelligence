# ADR-0011: Measure real public documents, and suggest what has no label

- Status: accepted
- Date: 2026-12-24

## Context

On 36 real public documents, the rules that did well on fictional ones found
about a third of the fields. One blank page made Snail refuse a whole document,
and many covers print a number, a title and a date without any label.

## Decision

- Keep the address, the fingerprint and the expected values of the documents,
  not the files: some may be read but not copied.
- Accept pages without text. Only a document with no readable page is refused.
- Offer unlabelled values of the first pages as choices, never as certain. One
  exception: a number with its revision repeated alone on several pages.
- Trust a label only on the first five pages; later pages quote other documents.
- Send the dates of signatures and approvals, and the rows of a history, to
  review. Never add a day to a date that prints only a month.
- Turn a page upright when its scanned lines are vertical, and show it upright.

## Consequences

Most fields now need at most one click, but about a third of them still need
that click. A label that exists only after page five also goes to review.
