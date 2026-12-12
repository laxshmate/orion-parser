int f(int *p) { return *(p ?: (int*)({ (void*)0; })); }
