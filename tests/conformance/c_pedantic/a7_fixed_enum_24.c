enum E : unsigned { A }; int g(void){ return _Generic(A, unsigned: 1, default: 0); }
