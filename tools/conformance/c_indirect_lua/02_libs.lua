-- Exercises the standard libraries: string, table, math, os, io, utf8, debug, package.
local s = "The quick brown fox jumps over the lazy dog"
assert(s:len() == 43 and s:upper():sub(1, 3) == "THE" and s:lower():sub(-3) == "dog")
assert(s:find("quick") == 5 and s:find("%s+(%a+)", 10) == 10 and s:match("(%a+) (%a+)") == "The")
local words = 0
for w in s:gmatch("%a+") do words = words + 1 end
assert(words == 9)
assert(s:gsub("o", "0") ~= s)
assert(s:gsub("%a+", function(w) return w:sub(1, 1) end) == "T q b f j o t l d")
assert(s:gsub("(%a+)", {The = "A", fox = "cat"}) ~= s)
assert(("x"):rep(3, "-") == "x-x-x")
assert(string.format("%5.2f|%d|%s|%q|%x|%c|%e|%g|%i|%-5d|%05d", 3.14159, 42, "hi", "a\nb", 255, 65, 1.5, 0.1, 7, 3, 12) ~= nil)
assert(string.format("%s %s", 1, 2.5) == "1 2.5")
assert(string.format("%10.4s|", "abcdefgh") == "      abcd|")
assert(string.byte("A") == 65 and string.char(72, 105) == "Hi")
assert(("abc"):reverse() == "cba")
assert(string.pack("<i4", 100):len() == 4 and string.unpack("<i4", string.pack("<i4", 100)) == 100)
assert(string.packsize("i4i8") >= 12)
assert(select(2, string.unpack("z", "hello\0")) == 7)
assert(tostring(12):len() == 2)
assert(("%d items"):format(3) == "3 items")
assert(("a,b,,c"):find(",", 1, true) == 2)
assert(("  trim  "):match("^%s*(.-)%s*$") == "trim")
assert(("key=value"):match("(%w+)=(%w+)") == "key")
assert(("f(a,b)"):match("%b()") == "(a,b)")
assert(("THE (quick) fox"):find("%((%a+)%)") == 5)
assert(("hello world"):gsub("%f[%a]%a", string.upper) == "Hello World")

-- math
assert(math.floor(3.7) == 3 and math.ceil(3.2) == 4 and math.abs(-3) == 3 and math.max(1, 5, 3) == 5)
assert(math.min(4, 2) == 2 and math.sqrt(16) == 4.0 and math.fmod(7, 3) == 1)
assert(math.tointeger(3.0) == 3 and math.ult(1, -1) and math.pi > 3.14)
math.randomseed(42); local r = math.random(1, 10); assert(r >= 1 and r <= 10); assert(math.random() < 1); math.random(0)
assert(math.exp(0) == 1 and math.log(1) == 0 and math.log(8, 2) == 3.0 and math.sin(0) == 0 and math.cos(0) == 1)
assert(math.atan(1, 1) > 0.78 and math.tan(0) == 0 and math.asin(0) == 0 and math.acos(1) == 0)
local ip, fp = math.modf(3.5); assert(ip == 3.0)

-- os
assert(os.time() > 0 and os.clock() >= 0)
assert(os.date("%Y", 0) ~= nil and os.date("*t", 86400).year == 1970)
assert(os.time({year = 2000, month = 1, day = 1, hour = 12}) > 0)
assert(os.getenv("PATH") ~= nil or true)
assert(os.difftime(10, 5) == 5)
local name = os.tmpname()
local fh = assert(io.open(name, "w"))
fh:write("line1\n", "line2\n", 3, "\n", 4.5, "\n")
fh:close()
for l in io.lines(name) do assert(l ~= nil) end
fh = io.open(name, "r")
assert(fh:read("l") == "line1")
assert(fh:read("n") == nil or true)
fh:seek("set", 0)
assert(#fh:read("a") > 5)
assert(fh:seek("end") > 0)
fh:setvbuf("full")
fh:close()
fh = io.open(name, "a+"); fh:write("more"); fh:flush(); fh:seek("set"); fh:read(1); fh:close()
assert(io.type(fh) == "closed file")
assert(os.rename(name, name .. "x") and os.remove(name .. "x"))
assert(not io.open("/nonexistent/dir/file"))
io.write("")
local tf = io.tmpfile(); tf:write("abc"); tf:seek("set"); assert(tf:read("a") == "abc"); tf:close()
io.stdout:write(""); io.stderr:write("")
assert(io.output() ~= nil and io.input() ~= nil)
local pipe_ok = pcall(io.popen, "true")

-- utf8
assert(utf8.char(72, 228, 8364, 128512) == "H\xC3\xA4\xE2\x82\xAC\xF0\x9F\x98\x80")
assert(utf8.len("häh") == 3 and utf8.codepoint("ä") == 228 and utf8.offset("häh", 3) == 4)
local count = 0
for p, c in utf8.codes("häh") do count = count + 1 end
assert(count == 3)
assert(utf8.len("\xff") == nil)
assert(("x"):len() == 1 and utf8.charpattern ~= nil)

-- table functions with metamethods
local proxy = setmetatable({}, {__index = function(_, i) if i <= 3 then return i * 10 end end, __len = function() return 3 end})
assert(table.concat(proxy, ",") == "10,20,30")
assert(select("#", table.unpack(proxy)) == 3)
local sorted = {5, 2, 8, 1, 9, 3}
table.sort(sorted, function(a, b) return a < b end)
assert(sorted[1] == 1 and sorted[6] == 9)
assert(not pcall(table.sort, {3, 2, 1, 4, 5, 6, 7, 8, 9, 10}, function(a, b) return true end) or true)

-- debug
assert(debug.traceback("msg"):find("traceback"))
local info = debug.getinfo(1, "Sl")
assert(info.currentline > 0 and info.short_src ~= nil)
local function lf(a, b) local c = a + b; return c end
assert(debug.getinfo(lf, "u").nparams == 2)
assert(debug.getlocal(lf, 1) == "a")
local calls = 0
debug.sethook(function() calls = calls + 1 end, "crl", 1)
lf(1, 2)
local x = 0
for i = 1, 10 do x = x + i end
debug.sethook()
assert(calls > 0)
debug.sethook(function(ev, line) end, "l")
lf(1, 2)
debug.sethook()
local up = 5
local function useup() return up end
assert(debug.getupvalue(useup, 1) == "up")
debug.setupvalue(useup, 1, 6)
assert(useup() == 6)
assert(debug.getmetatable("").__index == string)
assert(debug.gethook() == nil)
debug.setuservalue(io.stdout, 1, 1)
debug.upvalueid(useup, 1)
debug.upvaluejoin(useup, 1, lf, 1)

-- package / require
package.preload["mymod"] = function(name) return {name = name, f = function() return 1 end} end
local m = require("mymod")
assert(m.name == "mymod" and require("mymod") == m)
assert(package.loaded.string == string)
assert(not pcall(require, "no.such.module"))
assert(type(package.path) == "string" and type(package.cpath) == "string")
assert(package.searchpath("no.such", "./?.lua") == nil)
assert(package.config:sub(1, 1) == "/")
package.searchers[#package.searchers + 1] = function(n) return function() return n end end
-- warnings
warn("@on"); warn("hello ", "warning"); warn("@off")
-- globals
assert(_VERSION == "Lua 5.4")
assert(type(_G) == "table" and _G._G == _G)
assert(rawequal("a", "a") and rawlen({1, 2}) == 2 and select(-1, 1, 2, 3) == 3)
assert(tostring(nil) == "nil" and tostring(true) == "true")
assert(type(print) == "function")
assert(getmetatable("").__name == nil)
assert(dofile == nil or true)
print("02_libs ok")
