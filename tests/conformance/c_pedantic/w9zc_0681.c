int x, *p; void h(void) { l: goto *(volatile int *)p; &&l; }
