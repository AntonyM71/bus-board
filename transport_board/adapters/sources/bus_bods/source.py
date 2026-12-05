"""Bus departures from the Bus Open Data Service (BODS) timetable. Scheduled times only.

BODS publishes each region's timetable as one large GTFS zip (East Midlands is
about 200 MB). Once a day a background thread downloads it, keeps the rows for
one stop and the next week, and writes them to a small JSON cache. Polls read
the cache, so the board never waits on the download.
"""
from __future__ import annotations

import json
import os
import threading
import urllib.request
from datetime import date, datetime, time, timedelta
from pathlib import Path

from transport_board.core.domain import Departure, Mode
from transport_board.core.ports import Clock, SourceError

from .timetable import DAYS_AHEAD, build_cache

URL = "https://data.bus-data.dft.gov.uk/timetable/download/gtfs-file/{}/"
REFRESH_AFTER = timedelta(hours=24)
RETRY_AFTER = timedelta(minutes=30)
HORIZON = timedelta(hours=3)  # how far ahead get_departures looks


def _download(region: str, dest: Path) -> None:
    request = urllib.request.Request(URL.format(region), headers={"User-Agent": "transport-board"})
    with urllib.request.urlopen(request, timeout=60) as response, open(dest, "wb") as out:
        while chunk := response.read(1 << 20):
            out.write(chunk)


class BodsSource:
    def __init__(self, clock: Clock, region: str, data_dir: Path, download=_download, names: dict | None = None):
        self._names = names or {}  # timetable route code -> the name on the side of the bus
        self._clock = clock
        self._region = region
        self._dir = Path(data_dir)
        self._download = download
        self._caches: dict[str, dict] = {}
        self._errors: dict[str, str] = {}
        self._last_attempt: dict[str, datetime] = {}
        self._threads: dict[str, threading.Thread] = {}

    def _file(self, origin: str) -> Path:
        return self._dir / f"timetable_{origin}.json"

    def _refresh(self, origin: str, today: date) -> None:
        gtfs = self._dir / f"timetable_{origin}.zip.part"
        try:
            self._download(self._region, gtfs)
            cache = build_cache(gtfs, origin, today)
            tmp = self._file(origin).with_suffix(".tmp")
            tmp.write_text(json.dumps(cache), encoding="utf-8")
            os.replace(tmp, self._file(origin))
            self._caches[origin] = cache
            self._errors.pop(origin, None)
        except Exception as e:
            self._errors[origin] = f"timetable download failed: {e}"
        finally:
            gtfs.unlink(missing_ok=True)

    def get_departures(self, origin: str) -> list[Departure]:
        now = self._clock.now()
        if origin not in self._caches:
            try:
                self._caches[origin] = json.loads(self._file(origin).read_text(encoding="utf-8"))
            except (OSError, ValueError):
                pass
        cache = self._caches.get(origin)
        age = now.date() - date.fromisoformat(cache["built"]) if cache else None

        thread = self._threads.get(origin)
        busy = thread is not None and thread.is_alive()
        retry_due = origin not in self._last_attempt or now - self._last_attempt[origin] >= RETRY_AFTER
        if (cache is None or age >= REFRESH_AFTER) and not busy and retry_due:
            self._last_attempt[origin] = now
            self._threads[origin] = threading.Thread(target=self._refresh, args=(origin, now.date()), daemon=True)
            self._threads[origin].start()
            busy = True

        if cache is None:
            raise SourceError("downloading timetable" if busy else self._errors.get(origin, "no timetable"))
        if age > timedelta(days=DAYS_AHEAD):
            raise SourceError(self._errors.get(origin, "timetable cache expired"))

        out = []
        for day in (now.date() - timedelta(days=1), now.date()):  # yesterday: its after-midnight trips
            ymd = day.strftime("%Y%m%d")
            # GTFS times count from "noon minus 12h" and can pass 24:00:00.
            # ponytail: uses the clock's current UTC offset, so times on the far
            # side of a clock change are an hour out until the change happens.
            # Switch to ZoneInfo("Europe/London") (needs tzdata on Windows) if that matters.
            start = datetime.combine(day, time(12), now.tzinfo) - timedelta(hours=12)
            for c in cache["calls"]:
                if ymd in c["dates"]:
                    h, m, s = map(int, c["time"].split(":"))
                    scheduled = start + timedelta(hours=h, minutes=m, seconds=s)
                    if now <= scheduled <= now + HORIZON:
                        service = self._names.get(c["service"], c["service"])
                        out.append(Departure(Mode.BUS, c["operator"], service, c["destination"],
                                             frozenset(c["calls_at"]), scheduled))
        return out
