int shared(void);
static int helper(void) { return 1; }
int a_entry(void) { return helper() + shared(); }
