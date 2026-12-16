import json
ff = chr(12)
text = '水瀬 / Page 1: "はい"' + ff + ff + '森下 / Page 2: C:\\notes' + ff
print(json.dumps({"schema_version": 1, "pages": text.split(ff)}))
