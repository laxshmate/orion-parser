struct s { int m; }; void h(void) { enum s (*x)(void) __asm__("l"); }
