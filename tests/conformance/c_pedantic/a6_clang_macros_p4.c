#if __has_feature(c_atomic) && __has_extension(c_generic_selections) && !__has_feature(cxx_rvalue_references)
int ok;
#else
#error features
#endif
