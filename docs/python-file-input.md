# Summarize a freezer log from an explicit file

The [freezer example](../examples/python/freezer-summary.py) counts readings
warmer than −18 °C and reports the minimum, maximum and sum. It accepts
1–48 signed little-endian 16-bit measurements in tenths of a degree Celsius,
from −50.0 to 25.0 °C. There is no header. Missing, malformed or out-of-range
input fails before a summary is printed.

From a source checkout on Linux x86-64, with the Default ToyBoxes executable
available as `toyboxes`, create a small synthetic input and run:

~~~sh
work="$(mktemp -d)"
python3 -c 'import struct, sys; open(sys.argv[1], "xb").write(struct.pack("<6h", -200, -195, -175, -160, -181, -182))' "$work/readings.bin"
TOYBOXES_HOME="$work/unused-pool" toyboxes run examples/python/freezer-summary.toybox --input-file "$work/readings.bin"
~~~

The optional host Python command only creates sample bytes and needs no
third-party modules. If you already have a file in this format, specify
its path instead. The guest is given a private copy under the name
`input`, not the host filename or access to the containing directory.
Its manifest enables private storage only and denies network access.
The sample uses an absent pool path so it does not use an existing pool.

Expected output:

~~~json
{"samples":6,"warm_samples":2,"min_tenths":-200,"max_tenths":-160,"sum_tenths":-1093}
~~~
