#include "a.h"
#include <a.h>
#include "b.h"
#include <b.h>
#include <only_after.h>
#include <stdio.h>
#include "qn.h"
#if __has_include(<only_after.h>) && !__has_include(<nonexist.h>)
has_ok
#endif
end
