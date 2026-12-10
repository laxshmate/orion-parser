const char *s1 = u8"ü😀";
const unsigned short *s2 = u"ü😀";
const unsigned int *s3 = U"ü😀";
int arr[] = { 'a', u'ü', U'😀' };
int f(void) { return s1[0] + s2[0] + (int)s3[0] + arr[2]; }
