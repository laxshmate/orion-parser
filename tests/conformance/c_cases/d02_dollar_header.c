/* '$' in names coming from a quoted header: macros, an inline function, a struct and its members. */
#include "d02_dollar.h"

int walk$(struct hdr$node *n$)
{
    int sum$ = 0;
    while (n$) {
        sum$ += HDR$CLAMP(hdr$val(n$));
        n$ = n$->next$;
    }
    return sum$ ? sum$ : hdr$val(0);
}
