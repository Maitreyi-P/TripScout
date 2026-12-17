import calendar
from datetime import date, timedelta


def get_weekends(year: int, month: int) -> list[dict]:
    weekends = []
    for day in calendar.Calendar().itermonthdates(year, month):
        if day.month == month and day.weekday() == 4:
            weekends.append(
                {"depart": day.isoformat(), "return": (day + timedelta(days=2)).isoformat()}
            )
    return weekends
