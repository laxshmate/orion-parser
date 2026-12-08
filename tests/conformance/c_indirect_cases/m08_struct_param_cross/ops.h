struct ops { int (*cb)(int); };
int call(const struct ops *o, int v);
