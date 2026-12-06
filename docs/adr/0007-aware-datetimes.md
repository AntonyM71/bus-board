# 7. Adapters produce full timezone-aware datetimes

Status: Accepted

## Context

Timetables use times like "23:58" and "24:10", which turn ambiguous around midnight.

## Decision

Adapters turn every time into a full timezone-aware datetime. The core never parses clock-time strings.

## Consequences

The core needs no midnight handling; each adapter converts its own format.
