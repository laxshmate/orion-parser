int before(void) { return 1; }
#line 100 "other_name.c"
int after_line(void) { return before(); }
#line 7 "a14_line.c"
int back_again(void) { return after_line(); }
