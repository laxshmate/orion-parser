enum E : int { A }; int g(int e) { return _Generic(e, enum E : int { B }: 1, default: 0); }
