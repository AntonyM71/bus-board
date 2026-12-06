# 3. Ports are `typing.Protocol`s

Status: Accepted

## Context

The core needs a shared shape to call adapters through.

## Decision

Ports are `typing.Protocol`s. A class with the right method is an adapter; it needs no base class.

## Consequences

Adapters and test fakes are plain classes.
