int dv __attribute__((mode(DI)));
struct MS { char c; int d __attribute__((mode(DI))); };
enum { SD = sizeof dv, SMS = sizeof(struct MS), OMS = __builtin_offsetof(struct MS, d) };
