#include "a20_header.h"
#ifdef FEATURE_X
int feature(void) { return 1; }
#endif
#if defined(A) && B > 2
int never(void);
#elif 1
// 関数の説明
// 二行目
int usehdr(int q)
{
    return HDR_MACRO(q) + hdr_helper(q);
}
#endif
