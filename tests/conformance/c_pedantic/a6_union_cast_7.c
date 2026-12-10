union num { int i; float f; const char *s; }; struct P { int a; }; enum E { e0 };
union num a6(enum E e) { return (union num)e; }
