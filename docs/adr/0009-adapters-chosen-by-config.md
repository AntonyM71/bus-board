# 9. Choosing adapters is config

Status: Accepted

## Context

Households need different sources and displays.

## Decision

`main.py` holds two name-to-adapter tables, and `config.toml` names the source and display to use.

## Consequences

A new adapter is one file plus one line in `main.py`.
