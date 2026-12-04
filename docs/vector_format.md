# Test vector format (shared by Python and Verilog)
One operation per line:

ALLOC <pid> <size>     request memory
FREE  <pid>            release memory

Expected-result lines are added later for SW/HW comparison:

ALLOC 1 30 -> 0        allocated at address 0
ALLOC 2 900 -> FAIL    request could not be satisfied

Verilog side uses numeric pids and sizes only.