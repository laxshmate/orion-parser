/* another type than the definition's: the units compile, the linker joins by name */
#include "shared.h"
long d_use(void) { extern long twice(long); return twice(3L) + through(2); }
