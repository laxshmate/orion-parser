from lib import F
import re
f=F("javascript/modules.py")
print(re.search(r".*unpaired surrogate.*",f.s)[0])
