void f(void) {
  static _Thread_local int a[({ 2; })];
}
