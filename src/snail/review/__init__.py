"""Human-in-the-loop review package.

Planned responsibilities: review-queue policy (low confidence, missing
evidence, conflicts, schema violations), append-only decision history, and
reviewer assignment. Domain records live in ``snail.domain.models`` and persist
via ``snail.storage.repository``. The review policy engine and UI are not
implemented in M1.
"""
