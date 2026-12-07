static int hdr_helper(int x)
{
    if (x > 0)
        return x;
    return -x;
}
#define HDR_MACRO(y) hdr_helper(y)
