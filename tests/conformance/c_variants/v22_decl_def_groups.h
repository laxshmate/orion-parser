#include <stdio.h>
#include <stdlib.h>
#ifdef DBG
#  include <stdio.h>
   extern int dbg_level;
   extern void dbg_error(char *m);
#endif
