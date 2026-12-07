#define H1 "p08_inc.h"
#define H2 <stddef.h>
#define DIR inc/sub
#define STR(x) #x
#define XSTR(x) STR(x)
#include H1
#include H2
#include XSTR(DIR/sib.h)
#define LT <
#define NAME stdint
#define GT >
#include LT NAME.h GT
#define EMPTYH
#include EMPTYH
#include H1 extra
#include "p08_inc.h" extra
#include
#include <unterminated
#include 'q.h'
