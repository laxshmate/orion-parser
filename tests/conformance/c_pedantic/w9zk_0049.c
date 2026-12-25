typedef void F(void); _Static_assert(_Alignof(F) == 4, ""); int x[_Alignof(F) == 4 ? 1 : -1];
