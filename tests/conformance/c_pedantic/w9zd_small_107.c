struct t { char __attribute__((mode(SI))) x; }; _Static_assert(sizeof(struct t) == 4, "");
