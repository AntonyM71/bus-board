# 1. Ports and adapters

Status: Accepted

## Context

The board reads from sources (bus now, rail later) and draws on displays (console, e-ink, perhaps a browser). Swapping a source or display should leave the rules for choosing a bus untouched.

## Decision

`core/` imports only itself and five pure stdlib modules. Adapters import `core/` and never each other. `tests/test_architecture.py` enforces both rules.

## Consequences

Tests cover the core logic without I/O. A new source or display touches no core code. Breaking an import rule fails the tests.
