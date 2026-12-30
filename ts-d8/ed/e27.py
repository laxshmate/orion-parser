from lib import F
f=F("typescript/declarations.py"); r=f.r
r('''        """async_class_prefix : ASYNC_METHOD CLASS_MODIFIER
''','''        """async_class_prefix : ASYNC_METHOD ASYNC_METHOD
                              | async_class_prefix ASYNC_METHOD
                              | ASYNC_METHOD CLASS_MODIFIER
''')
f.w()
