struct q; struct q (*fp)(void); int y; void h(void) { y = fp(); }
