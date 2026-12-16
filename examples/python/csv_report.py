"""Summarize a CSV export; no files or credentials needed."""
import csv

reading_log = "\r\n".join([
    "site,temp_c,note",
    '"West, shed",27,"Fan ""on"""',
    '北口,33,"Hot\r\ncheck tomorrow"',
    "Greenhouse,29,Normal",
]) + "\r\n"

for row in csv.DictReader(reading_log.splitlines(True)):
    temp = int(row["temp_c"])
    if temp >= 27:
        print(row["site"] + ": " + str(temp) + " C")
