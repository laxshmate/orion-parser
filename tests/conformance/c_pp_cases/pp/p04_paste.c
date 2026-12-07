#define C(a,b) a##b
#define C3(a,b,c) a##b##c
#define E
C(,) C(x,) C(,y) C(E,E) C(E,x)
C3(,,) C3(a,,) C3(,,c) C3(,b,)
#define H(x) #x ## #x
H(a)
#define S(x) #x
#define LS(x) L ## #x
LS(abc)
C(+,+) C(-,=) C(<<,=) C(.,.) C(%:,%:) C(<,:)
C(1,e) C(1e,+) C(0x,1p) C(.,5)
C(/,/) 
C(a,1) C(_,_) C(u8,"x") C(L,'a')
#define P(x,y) x ## ## y
P(a,b)
#define VS(...) a ## __VA_ARGS__ ## b
VS() VS(1) VS(1,2)
