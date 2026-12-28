struct w { __builtin_va_list v; }; void h(struct w *p) { __builtin_va_arg(p->v, long); }
