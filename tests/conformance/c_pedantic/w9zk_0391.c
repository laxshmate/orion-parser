enum e { N = 8 }; struct z { char c; __attribute__((aligned((enum e)8))) int d; }; 
