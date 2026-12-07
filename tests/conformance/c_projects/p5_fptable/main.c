extern int (*ops[2])(int);
int first(int);
int main(void) { return ops[0](1) + ops[1](2) + first(3); }
