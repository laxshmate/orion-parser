#if 1
a
#elif 1/0
b
#elif garbage (((
c
#else
d
#endif
#if 0
#elif 1
e
#elif 1/0
f
#endif
#if 0
#else
g
#elif 1
h
#endif
#if 0
#else junk
#endif junk
#ifdef X junk
#endif
#ifdef 3
#endif
#ifdef
#endif
#ifndef "s"
#endif
#ifdef X Y
#endif
#if 0
#bogus directive
#include <nonexist_in_skipped.h>
'unterminated
"unterminated
#error not here
#elifdef X
#if 1/0
#endif
#else
i
#endif
#define Z
#elifdef Z
#elifndef Z
#if 0
#elifdef Z
j
#elifndef Z
k
#else
l
#endif
