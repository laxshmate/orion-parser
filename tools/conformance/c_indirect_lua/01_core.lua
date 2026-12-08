-- Exercises the core of Lua 5.4: calls, closures, metatables, errors, coroutines, load, goto, integer/float.
local function fib(n) if n < 2 then return n end return fib(n - 1) + fib(n - 2) end
assert(fib(15) == 610)

local function va(...) return select('#', ...), ... end
assert(va(1, nil, 3) == 3)
local t = table.pack(va(1, 2))
assert(t.n == 3)

-- metatables
local mt = {}
mt.__index = function(tbl, key) return key .. "!" end
mt.__newindex = function(tbl, key, v) rawset(tbl, key, v * 2) end
mt.__call = function(self, a, b) return a + b end
mt.__add = function(a, b) return 42 end
mt.__sub = function(a, b) return -1 end
mt.__mul = function() return 3 end
mt.__div = function() return 4 end
mt.__mod = function() return 5 end
mt.__pow = function() return 6 end
mt.__unm = function() return 7 end
mt.__idiv = function() return 8 end
mt.__band = function() return 9 end
mt.__bor = function() return 10 end
mt.__bxor = function() return 11 end
mt.__shl = function() return 12 end
mt.__shr = function() return 13 end
mt.__bnot = function() return 14 end
mt.__concat = function(a, b) return "cat" end
mt.__len = function() return 99 end
mt.__eq = function() return true end
mt.__lt = function() return true end
mt.__le = function() return false end
mt.__tostring = function() return "OBJ" end
mt.__close = function() end
mt.__gc = function() end
mt.__name = "MyType"
local o = setmetatable({}, mt)
local o2 = setmetatable({}, mt)
assert(o.foo == "foo!")
o.x = 21
assert(rawget(o, "x") == 42)
assert(o(1, 2) == 3)
assert(o + 1 == 42 and o - 1 == -1 and o * 2 == 3 and o / 2 == 4 and o % 2 == 5 and o ^ 2 == 6)
assert(-o == 7 and o // 1 == 8 and (o & 1) == 9 and (o | 1) == 10 and (o ~ 1) == 11)
assert((o << 1) == 12 and (o >> 1) == 13 and ~o == 14)
assert(o .. "x" == "cat" and #o == 99 and o == o2 and o < o2 and not (o <= o2))
assert(tostring(o) == "OBJ")
do local c <close> = o end

-- errors
local ok, err = pcall(function() error({code = 1}) end)
assert(not ok and err.code == 1)
ok, err = pcall(function() local x = nil; return x.y end)
assert(not ok)
ok, err = xpcall(function() error("boom") end, function(m) return "handled: " .. m end)
assert(not ok and err:find("handled"))
assert(select(2, pcall(error)) == nil)
ok = pcall(string.rep, "x", -1)
assert(ok)
ok, err = pcall(function() return 1 + {} end)
assert(not ok)
ok, err = pcall(function() return #5 end)
ok, err = pcall(function() local a = "x" + 1 end)

-- coroutines
local co = coroutine.create(function(a, b)
  local c = coroutine.yield(a + b)
  local d, e = coroutine.yield(c * 2)
  return d + e
end)
assert(select(2, coroutine.resume(co, 1, 2)) == 3)
assert(select(2, coroutine.resume(co, 10)) == 20)
assert(select(2, coroutine.resume(co, 1, 2)) == 3)
assert(coroutine.status(co) == "dead")
local gen = coroutine.wrap(function() for i = 1, 3 do coroutine.yield(i) end end)
assert(gen() == 1 and gen() == 2 and gen() == 3)
local co2 = coroutine.create(function() local x <close> = setmetatable({}, {__close = function() end}); coroutine.yield() end)
coroutine.resume(co2); coroutine.close(co2)
assert(coroutine.isyieldable() == false)
assert(coroutine.running())
-- yield across pcall
local co3 = coroutine.wrap(function() local ok, v = pcall(function() return coroutine.yield(1) end) return v end)
co3(); assert(co3(5) == 5)

-- load
assert(load("return 1 + 1")() == 2)
local parts = {"return ", "10", " * 2"}
local i = 0
assert(load(function() i = i + 1; return parts[i] end)() == 20)
local f = load("local a, b = ... ; return a * b", "chunk", "t", {})
assert(f(6, 7) == 42)
local dumped = string.dump(function(x) return x + 1 end)
assert(load(dumped, "dumped", "b")(1) == 2)
assert(not load("return +", "bad"))
assert(not pcall(load, "x", "x", "q"))

-- goto, integer division, bit ops, float/int
do
  local n = 0
  ::top::
  n = n + 1
  if n < 5 then goto top end
  assert(n == 5)
end
assert(7 // 2 == 3 and 7.0 // 2 == 3.0 and -7 // 2 == -4 and 7 % -3 == -2)
assert(math.type(1) == "integer" and math.type(1.0) == "float" and math.type("1") == nil)
assert(1 << 62 == 4611686018427387904 and 3 & 5 == 1 and 3 | 5 == 7 and 3 ~ 5 == 6)
assert(math.maxinteger + 1 == math.mininteger)
assert(tostring(1e15) == "1e+15" and tostring(10 // 1) == "10")
assert(tonumber("0x10") == 16 and tonumber("  12  ") == 12 and tonumber("z", 36) == 35)

-- tables
local tt = {}
for i = 1, 100 do tt[i] = (i * 37) % 101 end
table.sort(tt)
table.sort(tt, function(a, b) return a > b end)
assert(tt[1] >= tt[2])
table.insert(tt, 1, -5); table.insert(tt, 7); table.remove(tt, 1); table.remove(tt)
assert(table.concat({1, 2, 3}, ",") == "1,2,3")
assert(select('#', table.unpack({1, 2, 3})) == 3)
assert(#table.move({1, 2, 3}, 1, 3, 2) == 4)
local keys = 0
for k, v in pairs({a = 1, b = 2, 3, 4}) do keys = keys + 1 end
assert(keys == 4)
for i, v in ipairs({1, 2, 3}) do end
local weak = setmetatable({}, {__mode = "k"})
weak[{}] = 1
collectgarbage()
for _, mode in ipairs({"collect", "count", "step", "stop", "restart", "incremental", "generational", "incremental"}) do
  collectgarbage(mode)
end
assert(next({}) == nil)

-- varargs, closures, upvalues
local function counter()
  local c = 0
  return function() c = c + 1; return c end
end
local c1, c2 = counter(), counter()
c1(); c1(); c2()
assert(c1() == 3 and c2() == 2)
local fns = {}
for i = 1, 3 do fns[i] = function() return i end end
assert(fns[2]() == 2)
print("01_core ok")
