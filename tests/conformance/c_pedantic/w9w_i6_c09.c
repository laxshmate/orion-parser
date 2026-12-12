#pragma clang diagnostic ignored "-Wgnu-complex-integer"
void f(void) { _Complex int c = 0; int z = ((c)++); }
