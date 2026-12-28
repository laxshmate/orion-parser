struct q; struct q f(void); struct q { int a; }; void h(void) { f(); f().a; }
