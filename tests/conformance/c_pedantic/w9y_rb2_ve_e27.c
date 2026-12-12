int f(int p) { return _Generic(p ?: ({1;}), int: 1, default: 0); }
