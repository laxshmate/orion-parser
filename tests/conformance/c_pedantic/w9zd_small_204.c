struct t { char x __attribute__((mode(SI))); }; _Static_assert(sizeof(struct t) == 4, "");
