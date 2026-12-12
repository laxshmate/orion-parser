#pragma clang diagnostic error "-Wunused-label"
void f(int a) { switch (a) { default: L: ; } }
