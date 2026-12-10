union num { int i; float f; const char *s; }; struct P { int a; }; enum E { e0 };
union num a5(union num u) { return (union num)u; }
