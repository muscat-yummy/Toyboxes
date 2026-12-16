"""An offline report using two ordinary, explicitly frozen modules."""

from toy_station_summary import summarize

count, peak, total = summarize([-4, 27, 31])
print('{"count":' + str(count) + ',"peak_f10":' + str(peak) + ',"total_f10":' + str(total) + '}')
