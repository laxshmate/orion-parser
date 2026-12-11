unsigned long strlen(const char *);
enum { L1 = strlen("abc"), L2 = 1 + strlen("abcd") };
