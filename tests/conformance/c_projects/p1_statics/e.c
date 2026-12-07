int c_entry(void);
int helper(void);
int e_entry(void) { return helper() + c_entry(); }
