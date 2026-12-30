from lib import F
f=F("typescript/declarations.py"); r=f.r
r('''                              | CLASS_STATIC ASYNC_METHOD CLASS_MODIFIER
''','''                              | CLASS_STATIC ASYNC_METHOD CLASS_MODIFIER
                              | CLASS_STATIC ASYNC_METHOD ASYNC_METHOD
''')
f.w()
