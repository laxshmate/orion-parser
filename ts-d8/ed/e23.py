from lib import F
f=F("javascript/modules.py"); r=f.r
r('''        if p[1]["type"] == "Literal":
            try:''','''        if p[1]["type"] == "Literal" and self.check_export_names:
            try:''')
f.w()
f=F("typescript/pipeline.py"); r=f.r
r('''    check_duplicate_proto = False
''','''    check_duplicate_proto = False
    check_export_names = False
''')
f.w()
f=F("javascript/pipeline.py"); r=f.r
import re
m=re.search(r"\n    check_duplicate_proto = True.*\n",f.s); assert m, "no attr"
f.s=f.s.replace(m[0],m[0]+"    check_export_names = True    # that they are well-formed Unicode\n",1)
f.w()
f=F("/home/user/wt/tsd8/tools/conformance/check_ts_two_parsers.py"); r=f.r
r('''    pending = [tree["body"]]
''','''    pending, found = [tree["body"]], []
''')
r('''    found = []
    for start, end in abstract:''','''    for start, end in abstract:''')
r('''        elif item.__class__ is dict:
''','''        elif item.__class__ is dict:
            if "type" in item and "range" not in item:
                found.append(("without a place", item["type"], 0, 0))
                item["range"] = [0, 0]
            elif item.get("type") == "Identifier" and item["range"][0] != item["range"][1]:
                at = item["range"][0] - (bisect_left(wide, item["range"][0]) if wide else 0)
                if source[at:at + 1] != "\\\\" and not wide and not source.startswith(item["name"][:1], at):
                    found.append(("at another place than its name", item["name"], *item["range"]))
''')
r('''    pending, found = [tree["body"]], []
''','''    pending, found = [tree["body"]], []
''')
f.w()
