# 5. One primary state per row, plus facts

Status: Accepted

## Context

A departure can be late, live and nearly time to leave, all at once.

## Decision

Each row has one primary state, chosen by precedence: CANCELLED, MISSED, GO_NOW, SCHEDULED_ONLY, DELAYED, ON_TIME. `delay_minutes` and `live` sit beside the state.

## Consequences

A display can show "go now" and "4 late" together without deciding which state wins.
