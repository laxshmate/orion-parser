union num { int i; float f; const char *s; }; struct P { int a; }; enum E { e0 };
union num a1(int x) { return (union num)x; }
