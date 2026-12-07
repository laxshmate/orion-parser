static (*hp)();
static *ip;
extern fn2(), var2;
int user(void) { return fn2() + var2 + (ip ? *ip : 0) + (hp ? hp() : 0); }
