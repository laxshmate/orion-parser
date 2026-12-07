int shared(void); int b_entry(void);
static int helper(void);
int c_entry(void) { return helper() + shared() + b_entry(); }
static int helper(void) { return 3; }
