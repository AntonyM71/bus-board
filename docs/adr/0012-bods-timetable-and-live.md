# 12. Bus times come from the BODS timetable, cached per stop

Status: Accepted

## Context

BODS publishes regional GTFS timetables (about 200 MB zipped) and live vehicle positions (SIRI-VM), but no stop predictions.

## Decision

The `bus_bods` source downloads the region's GTFS zip in a background thread once a day, keeps one stop's calls for the coming week in `timetable_<stop>.json`, and answers polls from that.

The source derives live times from vehicle positions. It matches a live bus to a timetabled trip by operator and the time the bus left its first stop, because the feed's own journey numbers don't match the timetable's. It places the bus on the trip's last 45 minutes of route and assumes a late bus catches up only by the timetable's waiting time (departure minus arrival) at the stops still ahead of it, ours included, never becoming early; an early bus stays early. It ignores positions more than 300 m off the route or more than 5 minutes old, and leaves an ambiguous match as a timetable time. It fetches live data only while a bus's leave-by time is within `live_window_minutes` (or it is already following a bus), at most once a minute, and backs off up to 15 minutes after errors.

## Consequences

The board never waits on the download, and after a failed download it still has up to a week of timetable. Live times are estimates, and the source calls the API sparingly.
