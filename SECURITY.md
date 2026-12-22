# Security policy

Snail processes untrusted documents and may send selected content to external
model providers when explicitly configured. Security and privacy are part of
the core design, not a later add-on.

## Reporting a vulnerability

Please do not open a public issue containing exploit details, confidential
documents, or secrets. Contact the maintainers privately through GitHub (for
example a repository security advisory or direct maintainer contact) and include
a minimal reproduction if possible. We will acknowledge and coordinate a fix
and disclosure.

## Threat model summary

- **Malicious or malformed documents:** PDFs/images/Office files may contain
  malformed structures, huge decompressed streams, embedded scripts, or macros.
  Snail must never execute them and must enforce size/page/time limits.
- **Prompt injection:** document text, OCR output, and hidden text can contain
  instructions aimed at an LLM. Treat all document content as untrusted data,
  never as tool/schema instructions. Validate outputs deterministically and keep
  uncertain values in human review.
- **Data exfiltration / privacy:** local processing is the default. Remote
  providers are opt-in, must be visible in configuration, and should support
  redaction or per-document consent before upload.
- **Secrets:** provider keys and tokens come from environment variables or a
  secret manager, never from committed files, logs, database rows, or exports.
- **Evidence tampering:** exports and review actions must preserve provenance
  and append-only history; evidence spans must resolve to real source blocks.
- **Local API exposure:** the default local deployment is not designed to be
  exposed publicly without authentication, upload limits, and review of the
  threat model.

## Scope and limitations

The foundation scaffold has no parser, OCR, VLM, or upload endpoint yet. As
those adapters are added, this document and the architecture's security section
must be updated with concrete controls and tests.
