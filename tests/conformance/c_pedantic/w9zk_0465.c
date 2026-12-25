#pragma clang diagnostic ignored "-Wgnu-statement-expression"
int g(void) { return ({ 1; }); }
