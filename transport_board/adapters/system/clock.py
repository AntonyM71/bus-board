from datetime import datetime


class SystemClock:
    def now(self) -> datetime:
        # ponytail: uses the machine's timezone, so the Pi must be set to
        # Europe/London (raspi-config). Switch to ZoneInfo("Europe/London")
        # if that ever isn't true; on Windows that needs the tzdata package.
        return datetime.now().astimezone()
