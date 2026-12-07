#define S(x) #x
#define XS(x) S(x)
S(  a   "b\n"  'c' \ d )
S(@)
S("\\")
S(L"x")
S('\'')
S("a\"b")
S(  )
S(/* c */ a /* d */ b /* e */)
S(a
  b
  c)
S(a // c
 b)
S(XS(1))
XS(__LINE__)
XS(S(x))
S(\)
S(\n)
S('"')
S("'")
S(u8"x" U'y' u"z")
S(a,b)
#define S2(x,...) #x #__VA_ARGS__
S2(1) S2(1,2, 3 ,  4)
S(??=)
