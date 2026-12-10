enum { B1 = (_Bool)0.5, B2 = (_Bool)-0.25, B3 = (_Bool)0.0 };
_Static_assert((_Bool)0.5 == 1, "nonzero converts to 1");
int v[] = { B1, B2, B3 };
