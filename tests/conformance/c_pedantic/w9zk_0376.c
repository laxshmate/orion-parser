enum e { N = 8 }; struct z { int x __attribute__((aligned((enum e)8))); };
