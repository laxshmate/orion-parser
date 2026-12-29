int y; void h(int n) { _Static_assert(_Alignof(__typeof__(int[n])) == 4, ""); }
