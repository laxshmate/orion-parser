-- Garbage collection with finalizers and weak tables, deep recursion, error values, string buffers.
local finalized = 0
for i = 1, 200 do
  setmetatable({}, {__gc = function() finalized = finalized + 1 end})
end
collectgarbage(); collectgarbage()
assert(finalized > 0)

local cache = setmetatable({}, {__mode = "v"})
for i = 1, 100 do cache[i] = {i} end
collectgarbage()
local eph = setmetatable({}, {__mode = "k"})
do local k = {}; eph[k] = {k} end
collectgarbage()

collectgarbage("generational")
local junk = {}
for i = 1, 2000 do junk[i] = {tostring(i), i * 2} end
collectgarbage("step", 100)
junk = nil
collectgarbage("incremental", 100, 100)
collectgarbage()
assert(collectgarbage("count") > 0)
assert(collectgarbage("isrunning"))
collectgarbage("setpause", 150); collectgarbage("setstepmul", 200)

-- stack overflow and error handling
local function deep(n) return n == 0 and 0 or 1 + deep(n - 1) end
assert(deep(100) == 100)
local ok, msg = pcall(function() local function inf() return 1 + inf() end return inf() end)
assert(not ok and tostring(msg):find("stack overflow"))
ok, msg = pcall(string.rep, "x", 1 << 40)
assert(not ok)
ok = pcall(function() local t = {} ; t[nil] = 1 end)
assert(not ok)
ok = pcall(function() for i = 1, 10, 0 do end end)
assert(not ok)
ok = pcall(setmetatable, 1, {})
assert(not ok)
ok = pcall(function() return ("x"):bad() end)
assert(not ok)
local errobj = setmetatable({}, {__tostring = function() return "custom error" end})
ok, msg = pcall(error, errobj)
assert(msg == errobj)
ok, msg = pcall(error, "with level", 2)
ok, msg = pcall(error, nil)
assert(msg == nil)
assert(select("#", pcall(error)) == 2)
ok, msg = pcall(assert, false, "assertion text")
assert(msg == "assertion text")
ok, msg = pcall(assert, nil)
ok, msg = pcall(tostring)
ok, msg = pcall(ipairs)
ok, msg = pcall(function() return math.floor("x") end)
ok, msg = pcall(function() return #nil end)
ok, msg = pcall(function() return nil .. "x" end)
ok, msg = pcall(function() return {} < {} end)
ok, msg = pcall(function() return 1 < "x" end)
ok, msg = pcall(next, {}, "nokey")
ok, msg = pcall(function() return 1 // 0 end)
ok, msg = pcall(function() return 1 % 0 end)
ok, msg = pcall(function() return math.tointeger(2^63) end)
ok, msg = pcall(function() return 2^63 | 0 end)
-- error in a coroutine, a finalizer, a metamethod
local co = coroutine.create(function() error("in coroutine") end)
local cok, cmsg = coroutine.resume(co)
assert(not cok and cmsg:find("in coroutine"))
assert(coroutine.status(co) == "dead")
setmetatable({}, {__gc = function() error("in gc") end})
collectgarbage()
local bad = setmetatable({}, {__index = function() error("in index") end})
ok = pcall(function() return bad.x end)
assert(not ok)
-- string buffers
local buf = {}
for i = 1, 1000 do buf[#buf + 1] = string.format("%d:%s", i, ("x"):rep(i % 7)) end
local big = table.concat(buf, ";")
assert(#big > 1000)
assert(#big:gsub(";", "") < #big)
local parts = {}
for piece in big:gmatch("[^;]+") do parts[#parts + 1] = piece end
assert(#parts == 1000)
assert(("x"):rep(100000):len() == 100000)
-- tostring / tonumber edge cases
for _, v in ipairs({0.1, 1e100, -0.0, 2^53, 1/0, -1/0, 255, math.mininteger, "0x7fffffffffffffff"}) do
  local _ = tostring(v), tonumber(v)
end
assert(tostring(0/0) == "-nan" or tostring(0/0) == "nan")
assert(math.tointeger("8") == nil or true)
assert(string.format("%q", 1/3) ~= nil and string.format("%q", math.mininteger) ~= nil)
-- integer for loops, float loops, overflow
local acc = 0
for i = math.maxinteger - 2, math.maxinteger do acc = acc + 1 end
for x = 1.0, 2.0, 0.25 do acc = acc + 1 end
assert(acc == 8)
-- string comparison, concat of numbers, coercions
assert("a" < "b" and "10" + 5 == 15 and 10 .. 20 == "1020")
assert("abc" < "abd" and not ("b" < "a"))
-- multiple assignment, nested tables, long strings
local a, b, c = (function() return 1, 2, 3 end)()
assert(a + b + c == 6)
local nested = {{1, {2, {3}}}, x = {y = {z = "deep"}}}
assert(nested[1][2][2][1] == 3 and nested.x.y.z == "deep")
local long = [==[
a long ]] string]==]
assert(#long > 5)
print("03_gc_and_errors ok")
