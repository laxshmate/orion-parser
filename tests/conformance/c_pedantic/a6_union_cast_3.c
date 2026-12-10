union num { int i; float f; const char *s; }; struct P { int a; }; enum E { e0 };
union num a2(long x) { return (union num)x; }
