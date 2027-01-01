# ADR-0012: Describe tables and page breaks beside the blocks, and distrust vision models

- Status: accepted
- Date: 2027-01-01

## Context

Much of a technical document is in tables, and page breaks cut tables and
paragraphs. Some pages are too hard for OCR. SNL-203, SNL-204 and SNL-205 ask for
all three without losing the link between a value and its place on the page.

## Decision

- Never change, move or merge a block. `Document.tables` and `Document.passages`
  point at blocks, so evidence and review work as before.
- Read a table from its printed lines: a missing line between two squares is a
  merged cell. A closed shape that is not a rectangle refuses the whole grid.
- Without lines, accept only three aligned columns of short texts over three rows,
  and say `aligned`, because it is a guess.
- Join a table over a page break when nothing stands between its halves and the
  columns are the same, with a repeated header or from the bottom to the top of the
  page. Keep a repeated header once. Flag a row that the page may have cut
  (`row_may_be_cut`) and never merge it.
- Join a paragraph only when the last line is full, no sentence ends there, and the
  next page starts with a small letter.
- Keep headers and footers in the page, marked `metadata["running"]`: references are
  often written there.
- Ask a vision model only when one is configured, one page at a time, and only for
  pages that no other engine could read. Another computer needs https and
  `SNAIL_VLM_ALLOW_REMOTE=true`. Redirections are refused.
- A model can invent a text and then quote it, so a matching quote proves nothing.
  Every field read from a model goes to review, whatever the model says.
- Use the OpenAI chat format over the standard library: local servers offer it and no
  dependency is added.

## Consequences

- The export gains `tables` and `passages`. Older databases open as they are; an older
  Snail cannot open documents stored by this one.
- Fields are not extracted from table structure yet.
- Tables without lines and with wrapped cells or two columns are not found. Lines are
  not read on scans, so a scanned table can only be `aligned`.
- A paragraph whose next page starts with a capital or a digit stays in two parts.
- The adapter was tested with a simulated server. The reading quality of a real model
  is not measured, and no model is recommended.
- While a model answers, the review workspace cannot open another document.
