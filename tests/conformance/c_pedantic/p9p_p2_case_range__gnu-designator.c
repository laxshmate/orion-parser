#pragma clang diagnostic error "-Wgnu-designator"
void f(int x) { switch (x) { case 1 ... 2: break; } }
