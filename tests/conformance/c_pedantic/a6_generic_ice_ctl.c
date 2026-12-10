/* type-checking macro idiom: _Generic's controlling expression is not evaluated */
#define IS_UNSIGNED(x) _Generic((x), unsigned: 1, unsigned long: 1, default: 0)
static unsigned counter;
_Static_assert(IS_UNSIGNED(counter), "counter must be unsigned");
int f(long v) {
  enum { K = IS_UNSIGNED(v) };
  return K;
}
