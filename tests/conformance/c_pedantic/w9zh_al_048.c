union z { int a; } __attribute__((aligned(sizeof(double)))); int k[sizeof(union z) == 8 ? 1 : -1];
