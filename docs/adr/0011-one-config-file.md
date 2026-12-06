# 11. One config file, no environment variables

Status: Accepted

## Context

The board needs API keys as well as ordinary settings.

## Decision

API keys sit in `config.toml` with everything else. The board reads no environment variables.

## Consequences

Every setting lives in one file. Git ignores `config.toml`; on the Pi, only the service user should be able to read it.
