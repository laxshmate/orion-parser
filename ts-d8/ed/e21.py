from lib import F
f=F("typescript/pipeline.py"); r=f.r
r('''            result = self._parse_goal(source, collected, "script", strict_module=True, decisions=readings.first.decided())
''','''            result = self._parse_goal(source, collected, "script", strict_module=True, decisions=readings.first.decided(), absent=absent)
''')
r('''            result = self._parse_goal(source, collected, "module" if module else "script", decisions=readings.first.decided())
''','''            result = self._parse_goal(source, collected, "module" if module else "script", decisions=readings.first.decided(), absent=absent)
''')
r('''        module = readings.is_module()
        if len(parts)''','''        module = readings.is_module()
        # The compiler does not report a missing semicolon behind "declare".
        absent = [part for index in sorted(readings.gaps) for part in readings.gaps[index]] or None
        if len(parts)''')
f.w()
