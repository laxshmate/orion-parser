int decl_only(void);
#ifndef R12_H
#define R12_H
static inline int hinline(void) { if (decl_only()) return 1; return decl_only(); }
#define HCALL() decl_only()
#endif
