"""Aggregate a short list of Celsius readings using the checked converter."""

from toy_station_scale import fahrenheit_tenths


def summarize(readings):
    if type(readings) is not list or not (1 <= len(readings) <= 16):
        raise ValueError("expected a list of 1 to 16 readings")
    peak = None
    total = 0
    for reading in readings:
        fahrenheit = fahrenheit_tenths(reading)
        if peak is None or fahrenheit > peak:
            peak = fahrenheit
        total += fahrenheit
    return len(readings), peak, total
