struct q; struct q (*fp)(void); void h(void) { (*fp)(); }
