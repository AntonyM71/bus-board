# 2. Few third-party dependencies, at the edges only

Status: Accepted

## Context

The board runs on a Pi Zero 2 W and must be easy to install and keep running.

## Decision

Config is TOML (`tomllib`), tests are `unittest`, and the import check is a 20-line `ast` scan. The core and the bus source use the standard library alone. The e-ink display needs Pillow and the panel driver; the setup wizard's terminal side needs questionary and rich. Add a dependency only when a real adapter needs it.

## Consequences

The console board runs on Python 3.11+ alone. `requirements.txt` lists the third-party packages, and only the e-ink display and the wizard import them.
