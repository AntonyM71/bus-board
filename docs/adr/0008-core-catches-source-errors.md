# 8. The core catches every source exception

Status: Accepted

## Context

A source can fail through the network, bad data or a bug in the adapter.

## Decision

The core catches every source exception, not only `SourceError`. It keeps the last good data and reports the message in `SourceStatus.error`.

## Consequences

An adapter bug shows as a stale warning instead of a dead board.
