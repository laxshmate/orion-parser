int f(void);
void t(void) { for (_Static_assert(1, ""); f(); ) ; }
