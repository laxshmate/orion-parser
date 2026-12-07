int a_entry(void);
static int helper(void) { return 2; }
int shared(void) { return helper(); }
int b_entry(void) { return helper() + a_entry(); }
