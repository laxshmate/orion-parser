union t; typedef struct u { int q; } t; typedef int x __attribute__((aligned(_Generic("\"struct t", char *: 8))));
