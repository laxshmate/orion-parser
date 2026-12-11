typedef int di_int __attribute__((mode(DI)));
typedef unsigned qi_u __attribute__((mode(QI)));
typedef int hi_i __attribute__((mode(HI)));
typedef unsigned si_u __attribute__((mode(SI)));
typedef int ti_i __attribute__((mode(TI)));
typedef float sf_f __attribute__((mode(SF)));
typedef float df_f __attribute__((mode(DF)));
typedef float xf_f __attribute__((mode(XF)));
typedef float tf_f __attribute__((mode(TF)));
typedef int word_i __attribute__((mode(word)));
typedef int byte_i __attribute__((mode(byte)));
typedef int ptr_i __attribute__((mode(pointer)));
typedef int uw_i __attribute__((__mode__(__unwind_word__)));
typedef char qi_c __attribute__((mode(QI)));
typedef _Complex float sc_c __attribute__((mode(SC)));
typedef _Complex float dc_c __attribute__((mode(DC)));
enum {
  SDI = sizeof(di_int), SQI = sizeof(qi_u), SHI = sizeof(hi_i), SSI = sizeof(si_u), STI = sizeof(ti_i), ATI = _Alignof(ti_i),
  SSF = sizeof(sf_f), SDF = sizeof(df_f), SXF = sizeof(xf_f), AXF = _Alignof(xf_f), STF = sizeof(tf_f), ATF = _Alignof(tf_f),
  SW = sizeof(word_i), SB = sizeof(byte_i), SP = sizeof(ptr_i), SUW = sizeof(uw_i),
  NEG = (di_int)-1 < 0, UNS = (qi_u)-1 > 0, BIG = (di_int)1 << 40 != 0, QC = (qi_c)-1 < 0, SSC = sizeof(sc_c), SDC = sizeof(dc_c)
};
