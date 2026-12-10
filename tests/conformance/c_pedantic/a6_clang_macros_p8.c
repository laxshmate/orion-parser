#if __has_c_attribute(fallthrough) != 201910L || __has_c_attribute(maybe_unused) != 202106L || __has_c_attribute(gnu::packed) != 1
#error c attributes
#endif
int x;
