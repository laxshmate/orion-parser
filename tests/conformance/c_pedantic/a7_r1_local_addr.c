void f(void) { int y[3]; enum { X = &y[2] - &y[0] }; }
