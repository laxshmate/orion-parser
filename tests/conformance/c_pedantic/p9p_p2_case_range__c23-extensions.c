#pragma clang diagnostic error "-Wc23-extensions"
void f(int x) { switch (x) { case 1 ... 2: break; } }
