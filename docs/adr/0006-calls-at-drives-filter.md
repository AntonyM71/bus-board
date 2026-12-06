# 6. `Departure.calls_at` drives the destination filter

Status: Accepted

## Context

The board should show only buses going where the household wants to go. Left to themselves, sources would each filter differently.

## Decision

Adapters list the stop codes each service calls at. The core keeps rows that match the configured destinations. Adapters never filter.

## Consequences

The core holds the one filter and its tests.
