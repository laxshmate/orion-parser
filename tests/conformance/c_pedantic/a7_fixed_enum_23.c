enum E : int { A }; int f(enum E e) { return _Generic(e, int: 1, default: 0); }
