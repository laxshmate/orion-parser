#pragma clang diagnostic error "-Wzero-length-array"
void f(int x) { switch (x) { case 1 ... 2: break; } }
