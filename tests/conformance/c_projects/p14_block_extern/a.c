/* block-scope extern declarations: each call reaches the definition of another file, as the linker resolves it */
#include "shared.h"
int use_q(void) { extern int q(int); return q(1); }
int use_twice(void) { int twice(int); return twice(2); }
int use_vars(void) { extern int g; extern int tab[3]; g = tab[1]; return g; }
int use_nobody(void) { extern int nobody(int); return nobody(1); }
int use_shared(void) { return through(1); }
