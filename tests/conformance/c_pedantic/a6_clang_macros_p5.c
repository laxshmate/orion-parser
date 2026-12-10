#if __has_warning("-Wall") && !__has_warning("-Wno-such-warning") && __is_identifier(foo) && !__is_identifier(int)
int ok;
#else
#error checks
#endif
