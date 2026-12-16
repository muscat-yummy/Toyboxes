"""Checked integer temperature conversion for the offline report example."""


def fahrenheit_tenths(celsius):
    if type(celsius) is not int or celsius < -100 or celsius > 100:
        raise ValueError("temperature must be an integer from -100 to 100")
    return celsius * 18 + 320
