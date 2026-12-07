#ifdef HA
int hdr_a(int);
#define HCALL(x) hdr_a(x)
#else
#define HCALL(x) g(x)
#endif
