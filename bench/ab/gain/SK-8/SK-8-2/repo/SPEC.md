# Duration parsing
AC-1 parse_duration("90s") == 90 and parse_duration("2m") == 120.
AC-2 the units h, m and s may be combined: parse_duration("1h2m3s") == 3723.
AC-3 an unknown unit raises ValueError.
