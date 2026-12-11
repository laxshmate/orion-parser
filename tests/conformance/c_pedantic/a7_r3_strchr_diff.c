static const char h[] = "hello";
enum { S13 = __builtin_strchr(h, 'l') - h };
