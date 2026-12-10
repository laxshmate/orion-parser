/* portable fallthrough / maybe_unused macros, as many projects write them */
#if defined(__has_c_attribute)
# if __has_c_attribute(fallthrough)
#  define FALLTHROUGH [[fallthrough]]
# endif
# if __has_c_attribute(maybe_unused)
#  define MAYBE_UNUSED [[maybe_unused]]
# endif
#endif
#ifndef FALLTHROUGH
# define FALLTHROUGH ((void)0)
#endif
#ifndef MAYBE_UNUSED
# define MAYBE_UNUSED
#endif
int classify(int c) {
  MAYBE_UNUSED int scratch = 0;
  int r = 0;
  switch (c) {
  case 0:
    r += 1;
    FALLTHROUGH;
  case 1:
    r += 2;
    break;
  default:
    r = -1;
  }
  return r;
}
