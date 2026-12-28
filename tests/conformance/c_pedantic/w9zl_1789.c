#pragma clang diagnostic ignored "-Wgnu"
union t { int c; long d; }; struct z { int a; } __attribute__((aligned(sizeof(union t))));
