// MACROS: DBG
#include "v22_decl_def_groups.h"
int work(int x) {
    return x + 1;
}
#ifdef DBG
#include <stdlib.h>
int dbg_level = 3;

void dbg_error(char *m) {
    fprintf(stderr, "%s\n", m);
    exit(1);
}
#endif
