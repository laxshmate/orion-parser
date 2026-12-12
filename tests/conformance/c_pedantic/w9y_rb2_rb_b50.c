int f(int *p) { return _Generic(p, int*: u) ?: 1; }
