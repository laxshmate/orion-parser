enum E { A }; int g(enum E e) { return _Generic(e, enum E: 1, default: 0); }
