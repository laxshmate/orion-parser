int op_a(int); int op_b(int);
int (*ops[2])(int) = {op_a, op_b};
int first(int v) { return op_a(v); }
