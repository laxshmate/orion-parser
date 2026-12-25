#pragma clang diagnostic ignored "-Wgnu-designator"
int a[2] = { [0 ... 1] = 1 }; struct { int q; } b = { q: 1 };
