#include "r12.h"
#include "r12.h"
#define MKFN(name, body) int name(void) { return body; }
MKFN(pfa, 1)
MKFN(pfb, pfa() + hinline())
#define CAT(a,b) a##b
int CAT(pf, c)(void) { return CAT(pf, a)() + HCALL(); }
#if 0
int pfe(void) { return 0; }
#endif
#define BODY { if (pfa()) return 1; return 0; }
int pff(void) BODY
