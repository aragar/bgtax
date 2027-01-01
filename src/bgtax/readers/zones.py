"""Which day it was in Bulgaria at the time that a statement prints."""
from datetime import datetime, timedelta

UTC, NEW_YORK = "UTC", "New York"


def _sunday(year, month, n):
    """The nth Sunday of a month, or the last one for n = 0, at midnight."""
    first = datetime(year, month, 1) if n else datetime(year, month + 1, 1) - timedelta(7)
    return first + timedelta(6 - first.weekday() + 7 * max(n - 1, 0))


def other_day(time, zone=UTC):
    """The day in Bulgaria, if it is another one than in the statement. The clocks are worked out here, because Windows and the web page have no list of time zones."""
    utc, hour = time, timedelta(hours=1)
    if zone == NEW_YORK:            # summer time from the second Sunday of March to the first one of November, both at 02:00
        utc += (4 if _sunday(time.year, 3, 2) + 2 * hour <= time < _sunday(time.year, 11, 1) + 2 * hour else 5) * hour
    summer = _sunday(utc.year, 3, 0) + hour <= utc < _sunday(utc.year, 10, 0) + hour         # the same moment in the whole EU
    day = (utc + (3 if summer else 2) * hour).date()
    return day if day != time.date() else None
