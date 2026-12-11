static const char msg[] = "hello";
enum { T1 = __builtin_strlen(msg), T2 = __builtin_strcmp(msg, "help"), T3 = __builtin_strlen(msg + 3) };
