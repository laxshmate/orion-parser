struct t { int b; }; struct z { int x __attribute__((aligned(__builtin_types_compatible_p(struct t *, struct t *) * 8))); };
