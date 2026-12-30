P='@java.lang.annotation.Target(java.lang.annotation.ElementType.TYPE_USE) @interface An { int v(); } class Q<X> { } class C { } '
H='static boolean b; static <X> X f(X x) { return x; } static Object h(Object x) { return x; } '
o=open('v1.txt','w')
def w(n,s): o.write('### %s\n%s\n'%(n,P+s))
for fn in 'fh':
  for d,dn in (('var k = 102;','var'),('final var k = 102;','fvar'),('int k = 102;','int'),('var k = new C() { };','varc')):
    for fld in ('static final int k = 1;',''):
      call='%s(b ? new @An(v = k) Q<>() { } : null);'%fn
      t='%s_%s_%s'%(fn,dn,'F' if fld else '-')
      w('m_'+t,'class A { %s %s void m() { %s %s } }'%(H,fld,d,call))
      w('s_'+t,'class A { %s %s Object z = switch (1) { default -> { %s %s yield 1; } }; }'%(H,fld,d,call))
      w('l_'+t,'class A { %s %s Object z = switch (1) { default -> { final int k = 5; yield (Runnable) () -> { %s %s }; } }; }'%(H,fld,d,call))
      w('a_'+t,'class A { %s %s Object z = switch (1) { default -> { %s yield new C() { { %s } }; } }; }'%(H,fld,d,call))
  w('self_'+fn,'class A { %s static final int k = 1; Object z = switch (1) { default -> { var k = new C() { Object q = %s(b ? new @An(v = k) Q<>() { } : null); }; yield 1; } }; }'%(H,fn))
o.close()
