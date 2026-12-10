union num { int i; float f; const char *s; }; struct P { int a; }; enum E { e0 };
union num a3(const int x) { return (union num)x; }
