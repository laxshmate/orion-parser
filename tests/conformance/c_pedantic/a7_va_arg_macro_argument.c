#include <stdarg.h>
void g(int c, ...) { va_list ap; va_start(ap, c); (void)va_arg(ap, int(*)[-1]); va_end(ap); }
