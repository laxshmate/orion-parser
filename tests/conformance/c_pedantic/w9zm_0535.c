typedef int I4; void h(void) { __typeof__(({ struct u { int a : 2; } x; x.a; })) *x; }
