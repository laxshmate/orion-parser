void *adv(void *p, int n) { return p + n; }
long dist(void *a, void *b) { return a - b; }
void *inc(void *p) { p++; p += 4; return p - 1; }
int fsize(void) { return sizeof(void) + sizeof(void (*)(void)); }
