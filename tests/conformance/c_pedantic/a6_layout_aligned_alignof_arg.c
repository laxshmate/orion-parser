typedef struct {
  long long a __attribute__((__aligned__(__alignof__(long long))));
  long double b __attribute__((__aligned__(__alignof__(long double))));
} my_max_align_t;
struct C { char c; int x __attribute__((aligned(sizeof(double)))); };
_Static_assert(_Alignof(my_max_align_t) == 16 && sizeof(my_max_align_t) == 32, "max_align_t");
_Static_assert(sizeof(struct C) == 16 && __builtin_offsetof(struct C, x) == 8, "aligned(sizeof(double))");
