void f(void) { struct B { int b : sizeof ({ double d = 0; d; }) * 5; }; }
