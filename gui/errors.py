"""Cancellation is distinct from a recoverable task error."""


class Cancelled(Exception):
    pass


class CityScheduleNoProgress(RuntimeError):
    """An event was attempted but the next board did not confirm its cost."""
