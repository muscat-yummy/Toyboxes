"""Summarize readings using only the sandbox's private files and configuration."""
import json
import toyboxes

limit = int(toyboxes.env("LIMIT") or "30")
samples = [21, 26, 33, 29, 37]
report = {"limit": limit, "above": [n for n in samples if n > limit]}
toyboxes.write("report.json", json.dumps(report).encode())
saved = json.loads(toyboxes.read("report.json").decode())
print("Above", saved["limit"], ":", saved["above"])
