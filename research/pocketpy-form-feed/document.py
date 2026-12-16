import json

# A synthetic two-page excerpt; there is no source file to read.
text = '水瀬 / Page 1: "はい"' + chr(12) + '森下 / Page 2: C:\\notes'
encoded = json.dumps({"text": text})
if json.loads(encoded)["text"] != text:
    raise ValueError("document round trip changed the excerpt")
print(encoded)
