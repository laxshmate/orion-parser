int memcmp(const void *, const void *, unsigned long);
enum { L1 = memcmp("ab", "ab", 2) };
