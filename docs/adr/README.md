# Architecture decision records

Each file records one decision: its context, the decision and its consequences.

1. [Ports and adapters](0001-ports-and-adapters.md)
2. [Few third-party dependencies, at the edges only](0002-few-dependencies-at-the-edges.md)
3. [Ports are `typing.Protocol`s](0003-ports-are-protocols.md)
4. [The snapshot is frozen dataclasses](0004-frozen-snapshot.md)
5. [One primary state per row, plus facts](0005-one-state-per-row.md)
6. [`Departure.calls_at` drives the destination filter](0006-calls-at-drives-filter.md)
7. [Adapters produce full timezone-aware datetimes](0007-aware-datetimes.md)
8. [The core catches every source exception](0008-core-catches-source-errors.md)
9. [Choosing adapters is config](0009-adapters-chosen-by-config.md)
10. [Walk times are routed once, then cached](0010-walk-times-cached.md)
11. [One config file, no environment variables](0011-one-config-file.md)
12. [Bus times come from the BODS timetable, cached per stop](0012-bods-timetable-and-live.md)
13. [The first real display is e-ink, not a browser](0013-eink-not-browser.md)
