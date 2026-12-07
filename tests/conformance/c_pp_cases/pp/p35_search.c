// FLAGS: -I inc/i1 -I inc/i2 -isystem inc/sys
#include "same.h"
#include <same.h>
#include "only_i1.h"
#include <only_i2.h>
#include "inc/sub/nested.h"
#include "inc/./sub/../sib.h"
#include <only_isys.h>
__has_include_next(<same.h>)
