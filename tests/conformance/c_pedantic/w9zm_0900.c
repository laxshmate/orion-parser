int f(x, y) struct { union t { int a; } i; } x; int y; { return sizeof(union t); }
