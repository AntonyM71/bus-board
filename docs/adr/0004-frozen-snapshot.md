# 4. The snapshot is frozen dataclasses

Status: Accepted

## Context

Displays should draw, not decide.

## Decision

Displays receive a `BoardSnapshot` of frozen dataclasses and nothing else. Rows carry a semantic `RowState`, never colours or wording.

## Consequences

Each display picks its own wording and look, and none can alter the core's data.
