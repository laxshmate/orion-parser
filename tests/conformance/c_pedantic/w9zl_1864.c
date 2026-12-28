union t; typedef struct u { int q; } t; int x __attribute__((unused, aligned(_Generic("struct t", char *: 8))));
