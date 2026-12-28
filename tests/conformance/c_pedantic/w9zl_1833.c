#pragma GCC diagnostic ignored "-Wpedantic"
void h(void) { int x __attribute__((aligned(_Generic("union t {", char *: 8)))); }
