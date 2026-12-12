_Float16 a;
void f(void) { int r = _Generic(+a, float: 1, default: 2); int s = _Generic(a * 1, float: 1, _Float16: 2, default: 3); }
_Static_assert(_Generic((_Float16)1 + (_Float16)1, float: 1, _Float16: 2, default: 3) == 2, "");
