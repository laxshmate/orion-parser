union t; typedef struct u { int q; } t; struct z { int a; } __attribute__((section("struct t"), aligned(sizeof(__typeof__(enum t)))));
