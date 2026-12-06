# 10. Walk times are routed once, then cached

Status: Accepted

## Context

Leave-by times depend on the walk from home to the stop, and a guess is often wrong.

## Decision

With `home` and a feed `location` in config, startup asks routing.openstreetmap.de (OSRM, foot profile, no key) and stores the answer in `walk_cache.json`. It asks again only when a coordinate changes. `walk_minutes` is the fallback. This is start-up wiring in `main.py`, not a port: the core still just receives a walk time.

## Consequences

The board makes one request per address change. Setting `home` sends its coordinates to routing.openstreetmap.de; without it, everything stays local.
