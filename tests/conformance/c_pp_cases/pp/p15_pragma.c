#define N 4
#define STR "hi"
#pragma GCC diagnostic push
#pragma GCC diagnostic ignored "-Wformat"
#pragma STDC FP_CONTRACT ON
#pragma STDC FENV_ACCESS N
#pragma omp parallel for num_threads(N)
#pragma pack(N)
#pragma weak foo
#pragma message("msg " STR)
#pragma message "m2"
#pragma GCC warning "careful"
#pragma GCC system_header
_Pragma("pack(N)") x
#define DO_PRAGMA(x) _Pragma(#x) y
DO_PRAGMA(message("in macro"))
DO_PRAGMA(GCC dependency "p15_pragma.c")
#define P _Pragma("once")
_Pragma("GCC poison bad") ok
#pragma redefine_extname a b
#pragma unknown_thing N
#pragma
_Pragma(L"weak w")
_Pragma(u8"weak w")
_Pragma( "a\"b" )
