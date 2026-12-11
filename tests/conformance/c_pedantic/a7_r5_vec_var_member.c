int gv __attribute__((vector_size(16)));
struct M { char c; int v __attribute__((vector_size(8))); };
enum { SG = sizeof gv, AG = _Alignof(__typeof__(gv)), SM = sizeof(struct M), OM = __builtin_offsetof(struct M, v) };
