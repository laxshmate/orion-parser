enum e { N = 8 }; struct z { char c; int b : 3; int d : 5 __attribute__((aligned((enum e)8))); };
