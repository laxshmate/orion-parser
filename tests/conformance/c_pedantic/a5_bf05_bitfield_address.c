struct B { unsigned a : 3; };
int t(struct B *p) { return &p->a != 0; }
