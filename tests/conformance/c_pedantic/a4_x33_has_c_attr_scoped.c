#if __has_c_attribute(gnu::packed)
int a;
#endif
#if __has_c_attribute(clang::fallthrough)
int b;
#endif
int keep;
