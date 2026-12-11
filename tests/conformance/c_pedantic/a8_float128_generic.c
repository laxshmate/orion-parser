typedef float tf_t __attribute__((mode(TF)));
_Static_assert(_Generic((__float128)0, __float128: 1, default: 0), "");
_Static_assert(_Generic((tf_t)0, __float128: 1, default: 0), "");
_Static_assert(_Generic(1.0q + 1.0L, __float128: 1, default: 0), "");
