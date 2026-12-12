-- PoE2 Companion: обчислювальний сервер Path of Building 2 без GUI.
--
-- Запуск: cwd = bin/pob/src, `luajit ../pobserver.lua`.
-- Протокол: по одному JSON-об'єкту на рядок. stdin — запити {"id":1,"cmd":"ping",...},
-- stdout — тільки відповіді {"id":1,...} (і один рядок {"ready":true} після старту).
-- Увесь інший вивід PoB (print/ConPrintf/io.write) іде в stderr.
--
-- Команди: ping | load {xml} | synth {class, ascendancy, level, passives[], skills[], mainSkill?}
--          | equip {slot?, item} | compare {item, equipped?, slot?} | stats
-- item — нормалізований OCR-предмет (див. py_modules/pob.py normalize_item) або {raw = "текст PoB"}.

local STDOUT = io.stdout
local STDERR = io.stderr
local T0 = os.clock()

package.path = "../lua/?.lua;../runtime/lua/?.lua;../runtime/lua/?/init.lua;./?.lua;" .. package.path

-- ---------------------------------------------------------------- вивід PoB → stderr
local function errln(...)
	local t = { }
	for i = 1, select("#", ...) do t[#t + 1] = tostring((select(i, ...))) end
	STDERR:write(table.concat(t, "\t"), "\n")
end
print = errln
io.write = function(...) return STDERR:write(...) end

-- ---------------------------------------------------------------- заглушки SimpleGraphic
dofile("_SimpleGraphic.def.lua")
function GetVirtualScreenSize() return 1920, 1080 end
function ConPrintf(fmt, ...)
	local ok, s = pcall(string.format, fmt, ...)
	STDERR:write(ok and s or tostring(fmt), "\n")
end
function GetTime() return math.floor((os.clock() - T0) * 1000) end

__callbackTable__ = { }
function runCallback(name, ...)
	if __callbackTable__[name] then
		return __callbackTable__[name](...)
	elseif __mainObject__ and __mainObject__[name] then
		return __mainObject__[name](__mainObject__, ...)
	end
end

local l_require = require
function require(name)
	if name == "lcurl.safe" or name == "lzip" or name == "socket" then
		return nil
	end
	return l_require(name)
end

local json = require("dkjson")

local function send(obj)
	STDOUT:write(json.encode(obj), "\n")
	STDOUT:flush()
end

-- ---------------------------------------------------------------- старт PoB (як HeadlessWrapper, але без io.read)
local okLaunch, errLaunch = pcall(dofile, "Launch.lua")
if not okLaunch then
	send({ ready = false, error = "launch: " .. tostring(errLaunch) })
	os.exit(1)
end
launch.CheckForUpdate = function() end   -- без мережі й без UpdateCheck.lua
local okInit, errInit = pcall(function()
	runCallback("OnInit")
	runCallback("OnFrame")
end)
if not okInit or launch.promptMsg then
	send({ ready = false, error = tostring(launch.promptMsg or errInit) })
	os.exit(1)
end

build = launch.main.modes["BUILD"]
collectgarbage("setpause", 200)   -- Launch.lua ставить 400: швидше, але RSS росте вчетверо між збираннями
collectgarbage("collect")

local function frame()
	runCallback("OnFrame")
end

local function newBuild()
	if GlobalCache and GlobalCache.cachedData then
		wipeGlobalCache()
	end
	launch.main:SetMode("BUILD", false, "Companion")
	frame()
	build = launch.main.modes["BUILD"]
end

local function loadXML(xmlText, name)
	launch.main:SetMode("BUILD", false, name or "Companion", xmlText)
	frame()
	build = launch.main.modes["BUILD"]
	if launch.promptMsg then
		local msg = launch.promptMsg
		launch.promptMsg = nil
		error(msg, 0)
	end
end

local function rebuild()
	build.buildFlag = true
	frame()
end

-- ---------------------------------------------------------------- утиліти
local function lower(s) return (tostring(s or "")):lower() end
local function trim(s) return (tostring(s or "")):gsub("^%s+", ""):gsub("%s+$", "") end
local function squash(s) return lower(s):gsub("[^%w]", "") end

local function levenshtein(a, b, limit)
	local la, lb = #a, #b
	if math.abs(la - lb) > limit then return limit + 1 end
	local prev = { }
	for j = 0, lb do prev[j] = j end
	for i = 1, la do
		local cur = { [0] = i }
		local best = i
		local ca = a:byte(i)
		for j = 1, lb do
			local cost = (ca == b:byte(j)) and 0 or 1
			local v = math.min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + cost)
			cur[j] = v
			if v < best then best = v end
		end
		if best > limit then return limit + 1 end
		prev = cur
	end
	return prev[lb]
end

-- ---------------------------------------------------------------- бази предметів
local CLASS_ALIAS = {
	quarterstaff = "Staff", quarterstaves = "Staff", warstaff = "Staff", staves = "Staff", ["life flask"] = "Flask",
	["mana flask"] = "Flask", flasks = "Flask", ["body armours"] = "Body Armour", helmets = "Helmet",
	shields = "Shield", rings = "Ring", amulets = "Amulet", belts = "Belt", bows = "Bow", crossbows = "Crossbow",
	wands = "Wand", sceptres = "Sceptre", foci = "Focus", quivers = "Quiver", spears = "Spear", talismans = "Talisman",
	charms = "Charm", jewels = "Jewel", ["one hand swords"] = "One Hand Sword", ["two hand swords"] = "Two Hand Sword",
	["one hand maces"] = "One Hand Mace", ["two hand maces"] = "Two Hand Mace", ["one hand axes"] = "One Hand Axe",
	["two hand axes"] = "Two Hand Axe", daggers = "Dagger", claws = "Claw", flails = "Flail", bucklers = "Shield",
}

local baseIndex     -- { {name=, lname=, sq=, type=} }
local typeBySquash  -- squash(type) → type
local function ensureBaseIndex()
	if baseIndex then return end
	baseIndex, typeBySquash = { }, { }
	for name, list in pairs(data.itemBasesByName) do
		local base = type(list) == "table" and list[1]
		if type(name) == "string" and type(base) == "table" then
			baseIndex[#baseIndex + 1] = { name = name, lname = name:lower(), sq = squash(name), type = base.type }
			if base.type then typeBySquash[squash(base.type)] = base.type end
		end
	end
	table.sort(baseIndex, function(a, b) return #a.name > #b.name end)
end

local function resolveClass(cls)
	if not cls or cls == "" then return nil end
	ensureBaseIndex()
	local l = lower(trim(cls)):gsub("handed", "hand")
	if CLASS_ALIAS[l] then return CLASS_ALIAS[l] end
	local sq = l:gsub("[^%w]", "")
	if typeBySquash[sq] then return typeBySquash[sq] end
	local single = sq:gsub("s$", "")
	if typeBySquash[single] then return typeBySquash[single] end
	-- OCR: допускаємо 1–2 помилки в назві класу
	local best, bestD
	for tsq, t in pairs(typeBySquash) do
		local d = levenshtein(sq, tsq, 2)
		if d <= 2 and (not bestD or d < bestD) then best, bestD = t, d end
	end
	return best
end

-- Найдовша назва бази, що міститься в одному з рядків назви (без регістру); інакше нечіткий збіг.
local function findBase(nameLines, cls)
	ensureBaseIndex()
	local wantType = resolveClass(cls)
	local function okType(b) return not wantType or b.type == wantType end
	local lines = { }
	for _, l in ipairs(nameLines or { }) do
		local s = lower(trim(l)):gsub("^superior ", "")
		if s ~= "" then lines[#lines + 1] = s end
	end
	for pass = 1, 2 do   -- спершу з урахуванням класу, потім без нього
		for _, b in ipairs(baseIndex) do
			if pass == 2 or okType(b) then
				for _, l in ipairs(lines) do
					local s, e = l:find(b.lname, 1, true)
					if s and (s == 1 or l:sub(s - 1, s - 1):match("[^%w]")) and (e == #l or l:sub(e + 1, e + 1):match("[^%w]")) then
						return b.name, wantType
					end
				end
			end
		end
		if not wantType then break end
	end
	-- нечіткий збіг: вікна з тієї самої кількості слів, ≤ 1 помилка на 6 літер
	local best, bestScore
	for _, b in ipairs(baseIndex) do
		if okType(b) then
			local nWords = select(2, b.lname:gsub("%S+", "")) or 1
			for _, l in ipairs(lines) do
				local words = { }
				for w in l:gmatch("%S+") do words[#words + 1] = w end
				for i = 1, math.max(1, #words - nWords + 1) do
					local win = table.concat(words, "", i, math.min(#words, i + nWords - 1)):gsub("[^%w]", "")
					local limit = math.max(1, math.floor(#b.sq / 6))
					local d = levenshtein(win, b.sq, limit)
					if d <= limit then
						local score = d - #b.sq / 100
						if not bestScore or score < bestScore then best, bestScore = b.name, score end
					end
				end
			end
		end
	end
	return best, wantType
end

-- ---------------------------------------------------------------- предмет із нормалізованого OCR
local RARITY = { normal = "NORMAL", magic = "MAGIC", rare = "RARE", unique = "UNIQUE", relic = "RELIC" }

local function makeItem(spec)
	if type(spec) == "string" then spec = { raw = spec } end
	if type(spec) ~= "table" then return nil, { error = "bad_item" } end
	local raw
	if spec.raw then
		raw = spec.raw
	else
		local names = spec.names or { }
		local baseName = findBase(names, spec.cls)
		if not baseName then
			return nil, { error = "unknown_base", names = names, cls = spec.cls }
		end
		local rarity = RARITY[lower(spec.rarity)] or "RARE"
		local out = { "Rarity: " .. rarity:sub(1, 1) .. rarity:sub(2):lower() }
		if rarity == "NORMAL" or rarity == "MAGIC" then
			out[#out + 1] = baseName
		else
			local title = names[1] and trim(names[1]) or baseName
			if lower(title) == lower(baseName) then title = "Companion " .. baseName end
			out[#out + 1] = title:lower():gsub("(%a)([%w']*)", function(a, b) return a:upper() .. b end)
			out[#out + 1] = baseName
		end
		if tonumber(spec.ilvl) then out[#out + 1] = "Item Level: " .. math.floor(tonumber(spec.ilvl)) end
		if tonumber(spec.quality) and tonumber(spec.quality) > 0 then
			out[#out + 1] = "Quality: +" .. math.floor(tonumber(spec.quality)) .. "%"
		end
		if spec.sockets and spec.sockets ~= "" then out[#out + 1] = "Sockets: " .. spec.sockets end
		local rl = type(spec.req) == "table" and tonumber(spec.req.level)
		if rl and rl > 0 and rl <= 100 then out[#out + 1] = "Requires Level " .. math.floor(rl) end
		local imp, mods = spec.implicits or { }, spec.mods or { }
		out[#out + 1] = "Implicits: " .. #imp
		for _, l in ipairs(imp) do out[#out + 1] = l end
		for _, l in ipairs(mods) do out[#out + 1] = l end
		if spec.corrupted then out[#out + 1] = "Corrupted" end
		raw = table.concat(out, "\n")
	end
	local ok, item = pcall(function()
		local it = new("Item"):Item(raw)
		if it.base then
			it:NormaliseQuality()
			it:BuildModList()
		end
		return it
	end)
	if not ok then return nil, { error = "item_parse", detail = tostring(item) } end
	if not item.base then return nil, { error = "unknown_base", names = spec.names, cls = spec.cls } end
	return item
end

local function unparsedLines(item)
	local out = { }
	for _, list in ipairs({ item.implicitModLines or { }, item.explicitModLines or { } }) do
		for _, ml in ipairs(list) do
			if ml.extra then out[#out + 1] = ml.line end
		end
	end
	return out
end

-- ---------------------------------------------------------------- слоти
local SLOT_ORDER = { "Weapon 1", "Weapon 2", "Helmet", "Body Armour", "Gloves", "Boots", "Amulet", "Ring 1", "Ring 2",
	"Ring 3", "Belt", "Flask 1", "Flask 2", "Charm 1", "Charm 2", "Charm 3" }
local SLOT_RANK = { }
for i, s in ipairs(SLOT_ORDER) do SLOT_RANK[s] = i end

local function currentWeaponSet()
	local env = build.calcsTab and build.calcsTab.mainEnv
	return env and env.weaponSet or build.itemsTab.activeItemSet.weaponSet or 1
end

local function candidateSlots(item)
	local itemsTab = build.itemsTab
	local ws = currentWeaponSet()
	local out = { }
	for slotName, slot in pairs(itemsTab.slots) do
		local ok, valid = pcall(itemsTab.IsItemValidForSlot, itemsTab, item, slotName)
		if ok and valid and not slot.nodeId and not slot.inactive and (not slot.weaponSet or slot.weaponSet == ws) then
			local shown = true
			if not slot.weaponSet and slot.shown then
				local okS, v = pcall(slot.shown)
				shown = not okS or v
			end
			if shown then out[#out + 1] = slotName end
		end
	end
	table.sort(out, function(a, b)
		local ra, rb = SLOT_RANK[a] or 99, SLOT_RANK[b] or 99
		if ra ~= rb then return ra < rb end
		return a < b
	end)
	return out
end

local function equipItem(item, slotName)
	local itemsTab = build.itemsTab
	local slot = itemsTab.slots[slotName]
	if not slot then return false end
	local old = itemsTab.items[slot.selItemId]
	itemsTab:AddItem(item, true)
	slot:SetSelItemId(item.id)
	if old and old ~= item then
		local stillUsed = false
		for name, s in pairs(itemsTab.slots) do
			if name ~= slotName and s.selItemId == old.id then stillUsed = true end
		end
		if not stillUsed then pcall(itemsTab.DeleteItem, itemsTab, old, true) end
		slot:SetSelItemId(item.id)
	end
	rebuild()
	return true
end

-- ---------------------------------------------------------------- стати
local STAT_KEYS = { "CombinedDPS", "FullDPS", "TotalDPS", "TotalDot", "TotalEHP", "Life", "EnergyShield", "Mana", "Spirit",
	"SpiritUnreserved", "Armour", "Evasion", "FireResist", "ColdResist", "LightningResist", "ChaosResist",
	"MissingFireResist", "MissingColdResist", "MissingLightningResist", "MissingChaosResist",
	"FireResistOverCap", "ColdResistOverCap", "LightningResistOverCap", "ChaosResistOverCap",
	"EffectiveMovementSpeedMod", "Str", "Dex", "Int", "ReqStr", "ReqDex", "ReqInt", "BlockChance", "SpellBlockChance" }

local function num(v) return type(v) == "number" and v == v and v or 0 end

local function pickStats(o)
	o = o or { }
	local s = { }
	for _, k in ipairs(STAT_KEYS) do s[k] = num(o[k]) end
	s.MovementSpeed = (o.EffectiveMovementSpeedMod and num(o.EffectiveMovementSpeedMod) or 1) * 100 - 100
	s.MinionCombinedDPS = o.Minion and num(o.Minion.CombinedDPS) or 0
	return s
end

local function mainSkillName()
	local ok, name = pcall(function()
		local sg = build.skillsTab.socketGroupList[build.mainSocketGroup]
		local sk = sg and sg.displaySkillList and sg.displaySkillList[sg.mainActiveSkill or 1]
		return sk and sk.activeEffect and sk.activeEffect.grantedEffect and sk.activeEffect.grantedEffect.name
	end)
	return ok and name or nil
end

local function currentStats()
	local s = pickStats(build.calcsTab.mainOutput)
	return { stats = s, level = build.characterLevel, mainSkill = mainSkillName(),
		class = build.spec.curClassName, ascendancy = build.spec.curAscendClassName }
end

local function pct(b, n)
	if b > 0 then return (n - b) / b * 100 end
	if n > 0 then return 100 end
	return 0
end

local function round(x, d)
	local m = 10 ^ (d or 2)
	return math.floor(x * m + 0.5) / m
end

local function delta(bs, ns)
	local dpsKey = "CombinedDPS"
	if bs.CombinedDPS <= 0 and ns.CombinedDPS <= 0 and (bs.MinionCombinedDPS > 0 or ns.MinionCombinedDPS > 0) then
		dpsKey = "MinionCombinedDPS"
	end
	local d = {
		["CombinedDPS%"] = round(pct(bs[dpsKey], ns[dpsKey])),
		["TotalEHP%"] = round(pct(bs.TotalEHP, ns.TotalEHP)),
	}
	for _, k in ipairs({ "Life", "EnergyShield", "Mana", "Spirit", "Armour", "Evasion", "FireResist", "ColdResist",
		"LightningResist", "ChaosResist", "MovementSpeed" }) do
		d[k] = round(ns[k] - bs[k])
	end
	return d, dpsKey
end

local function changeList(bo, no)
	local out, seen = { }, { }
	for _, st in ipairs(build.displayStats or { }) do
		local k = st.stat
		if k and not st.childStat and not seen[k] then
			local b, n = bo[k], no[k]
			if type(b) == "number" and type(n) == "number" and math.abs(n - b) > 0.005 then
				seen[k] = true
				out[#out + 1] = { stat = k, label = st.label, base = round(b), new = round(n), lowerIsBetter = st.lowerIsBetter or nil }
				if #out >= 25 then break end
			end
		end
	end
	return out
end

local function hardFlags(item, bs, ns)
	local caps, req = { }, { }
	for _, e in ipairs({ "Fire", "Cold", "Lightning", "Chaos" }) do
		if bs["Missing" .. e .. "Resist"] <= 0 and ns["Missing" .. e .. "Resist"] > 0 then
			caps[#caps + 1] = e
		end
	end
	for _, a in ipairs({ "Str", "Dex", "Int" }) do
		local need = ns["Req" .. a] - ns[a]
		if need > 0 and not (bs["Req" .. a] - bs[a] >= need) then
			req[#req + 1] = { attr = a, need = math.ceil(need) }
		end
	end
	local lvl = item.requirements and tonumber(item.requirements.level)
	if lvl and lvl > (build.characterLevel or 1) then
		req[#req + 1] = { attr = "Level", need = lvl - build.characterLevel }
	end
	return caps, req
end

local function compareIn(item, slotName, calcFunc, calcBase)
	local selItem = build.itemsTab.items[build.itemsTab.slots[slotName].selItemId]
	local out = calcFunc({ repSlotName = slotName, repItem = item })
	local bs, ns = pickStats(calcBase), pickStats(out)
	local d, dpsKey = delta(bs, ns)
	local caps, req = hardFlags(item, bs, ns)
	return {
		slot = slotName,
		replacing = selItem and selItem.name or nil,
		base = bs, new = ns, delta = d, dpsStat = dpsKey,
		capsLost = caps, reqMissing = req,
		changes = changeList(calcBase, out),
	}
end

-- ---------------------------------------------------------------- синтез збірки з .build
local passiveIds
local function loadPassiveIds()
	if passiveIds == nil then
		local ok, t = pcall(dofile, "../passives.lua")
		passiveIds = ok and type(t) == "table" and t or { }
	end
	return passiveIds
end

local CLASS_ATTR = {
	Warrior = { "Strength" }, Ranger = { "Dexterity" }, Huntress = { "Dexterity", "Strength" },
	Mercenary = { "Strength", "Dexterity" }, Monk = { "Dexterity", "Intelligence" }, Sorceress = { "Intelligence" },
	Witch = { "Intelligence" }, Druid = { "Strength", "Intelligence" }, Duelist = { "Strength", "Dexterity" },
	Shadow = { "Dexterity", "Intelligence" }, Templar = { "Strength", "Intelligence" }, Marauder = { "Strength" },
}

local function findGem(id)
	local g = tostring(id or "")
	-- у .build і в самому PoB трапляються обидва варіанти: Metadata/Items/Gem/… і Metadata/Items/Gems/…
	local v = data.gemsByGameId[g] or data.gemsByGameId[(g:gsub("/Gem/", "/Gems/"))]
		or data.gemsByGameId[(g:gsub("/Gems/", "/Gem/"))]
	if not v then
		local tail = lower(g:match("([^/]+)$") or g)
		for gid, variants in pairs(data.gemsByGameId) do
			if lower(gid:match("([^/]+)$") or gid) == tail then v = variants break end
		end
	end
	if not v then return nil end
	local first
	for _, gem in pairs(v) do
		if gem.variantId and gem.gameId and gem.variantId == gem.gameId:match("([^/]+)$") then return gem end
		first = first or gem
	end
	return first
end

local function gemLevelFor(gem, charLevel)
	local ge = gem.grantedEffect
	if not ge or not ge.levels then return 1 end
	local maxLevel = gem.naturalMaxLevel or #ge.levels
	if not ge.levels[maxLevel] then maxLevel = #ge.levels end
	for lv = maxLevel, 1, -1 do
		local l = ge.levels[lv]
		if l and (l.levelRequirement or 0) <= charLevel then return lv end
	end
	return 1
end

local function xmlChild(node, elem)
	for _, c in ipairs(node) do
		if type(c) == "table" and c.elem == elem then return c end
	end
end

local function questConfig(level)
	-- нагороди за квести, які персонаж такого рівня вже мав би; штраф резистів за актом
	local inputs, act = { }, 1
	for _, q in ipairs(data.questRewards or { }) do
		local reached = (q.AreaLevel or 1) <= level
		if reached and tonumber(q.Act) and tonumber(q.Act) > act then act = tonumber(q.Act) end
		if q.useConfig ~= false and q.Stat then
			inputs["quest" .. q.Description .. q.Area .. q.Info] = reached
		end
	end
	local penalty = level >= 65 and -60 or math.max(-50, -10 * (act - 1))
	return inputs, penalty
end

local function synth(req)
	local level = math.max(1, math.min(100, math.floor(tonumber(req.level) or 1)))
	newBuild()
	local tree = build.spec.tree
	local classId, ascendId
	if req.ascendancy and tree.internalAscendNameMap[req.ascendancy] then
		local m = tree.internalAscendNameMap[req.ascendancy]
		classId, ascendId = m.classId, m.ascendClassId
	elseif req.ascendancy and tree.ascendNameMap[req.ascendancy] then
		local m = tree.ascendNameMap[req.ascendancy]
		classId, ascendId = m.classId, m.ascendClassId
	end
	if not classId and req.class then
		for cid, c in pairs(tree.classes) do
			if lower(c.name) == lower(req.class) then classId = cid end
		end
		ascendId = 0
	end
	if not classId then return { error = "unknown_class", class = req.class, ascendancy = req.ascendancy } end
	local className = tree.classes[classId].name

	-- пасивки: id .build → hash; невідомі (квестові тощо) пропускаємо
	local ids = loadPassiveIds()
	local nodes, unknown, attrNodes = { }, { }, { }
	for _, p in ipairs(req.passives or { }) do
		local pid = type(p) == "table" and p.id or p
		local h = ids[pid] or tonumber(pid)
		if not h and type(pid) == "string" then
			for nid, n in pairs(tree.nodes) do
				if n.stringId == pid then h = nid break end
			end
		end
		if h and tree.nodes[h] then
			nodes[#nodes + 1] = h
			if tree.nodes[h].isAttribute then attrNodes[#attrNodes + 1] = h end
		elseif not tostring(pid):match("^QuestFlag") then
			unknown[#unknown + 1] = tostring(pid)
		end
	end
	-- «+5 до будь-якого атрибута»: у .build вибору нема — чергуємо атрибути класу
	local attrs = CLASS_ATTR[className] or { "Strength", "Dexterity", "Intelligence" }
	local lists = { Strength = { }, Dexterity = { }, Intelligence = { } }
	table.sort(attrNodes)
	for i, h in ipairs(attrNodes) do
		local a = attrs[(i - 1) % #attrs + 1]
		table.insert(lists[a], h)
	end

	-- XML порожньої збірки як шаблон
	local xmlLib = require("xml")
	local doc = xmlLib.ParseXML(build:SaveDB("Companion"))
	local root = doc[1]
	local B = xmlChild(root, "Build")
	B.attrib.level = tostring(level)
	B.attrib.characterLevelAutoMode = "false"

	local treeX = xmlChild(root, "Tree")
	local spec = xmlChild(treeX, "Spec")
	local keep = { }
	for k, v in pairs(spec.attrib) do keep[k] = v end
	spec.attrib = { treeVersion = keep.treeVersion or latestTreeVersion, classId = tostring(classId),
		ascendClassId = tostring(ascendId or 0), nodes = table.concat(nodes, ","), title = "Companion" }
	for i = #spec, 1, -1 do spec[i] = nil end
	spec[1] = { elem = "Overrides", { elem = "AttributeOverride", attrib = {
		strNodes = table.concat(lists.Strength, ","), dexNodes = table.concat(lists.Dexterity, ","),
		intNodes = table.concat(lists.Intelligence, ",") } } }

	-- вміння: кожен активний гем — окрема група з його сапортами
	local skillsX = xmlChild(root, "Skills")
	local set = xmlChild(skillsX, "SkillSet")
	if not set then
		set = { elem = "SkillSet", attrib = { id = "1" } }
		skillsX[#skillsX + 1] = set
	end
	for i = #set, 1, -1 do set[i] = nil end
	local unknownGems, mainIdx, groups = { }, nil, 0
	for _, s in ipairs(req.skills or { }) do
		local sd = type(s) == "table" and s or { id = s }
		local gem = findGem(sd.id)
		if gem then
			groups = groups + 1
			local g = { elem = "Skill", attrib = { enabled = "true", mainActiveSkill = "1", includeInFullDPS = "false" } }
			g[1] = { elem = "Gem", attrib = { gemId = gem.gameId, variantId = gem.variantId, skillId = gem.grantedEffectId,
				nameSpec = gem.nameSpec or gem.name, level = tostring(gemLevelFor(gem, level)), quality = "0", enabled = "true" } }
			for _, sup in ipairs(sd.supports or sd.support_skills or { }) do
				local sg = findGem(type(sup) == "table" and sup.id or sup)
				if sg then
					g[#g + 1] = { elem = "Gem", attrib = { gemId = sg.gameId, variantId = sg.variantId, skillId = sg.grantedEffectId,
						nameSpec = sg.nameSpec or sg.name, level = tostring(gemLevelFor(sg, level)), quality = "0", enabled = "true" } }
				else
					unknownGems[#unknownGems + 1] = tostring(type(sup) == "table" and sup.id or sup)
				end
			end
			set[#set + 1] = g
			if req.mainSkill and (lower(req.mainSkill) == lower(sd.id) or lower(req.mainSkill) == lower(gem.name)
				or lower(req.mainSkill) == lower(gem.nameSpec)) then
				mainIdx = groups
			end
		else
			unknownGems[#unknownGems + 1] = tostring(sd.id)
		end
	end
	B.attrib.mainSocketGroup = tostring(mainIdx or 1)
	B.attrib.mainSkillIndex = nil

	-- конфіг: квестові нагороди за рівнем, штраф резистів
	local configX = xmlChild(root, "Config")
	if configX then
		local cset = xmlChild(configX, "ConfigSet") or configX
		local inputs, penalty = questConfig(level)
		for i = #cset, 1, -1 do
			local c = cset[i]
			if type(c) == "table" and c.elem == "Input" and c.attrib and (c.attrib.name == "resistancePenalty" or inputs[c.attrib.name] ~= nil) then
				table.remove(cset, i)
			end
		end
		cset[#cset + 1] = { elem = "Input", attrib = { name = "resistancePenalty", number = tostring(penalty) } }
		for name, on in pairs(inputs) do
			cset[#cset + 1] = { elem = "Input", attrib = { name = name, boolean = on and "true" or "false" } }
		end
	end

	loadXML(assert(xmlLib.ComposeXML(root)), "Companion")
	rebuild()
	if not mainIdx and groups > 1 then
		-- головне вміння не задане або PoB його не знає: беремо групу з найбільшим DPS серед «бойових»
		local best, bestDps = 1, -1
		local tried = 0
		for idx, sg in ipairs(build.skillsTab.socketGroupList) do
			local gem = sg.gemList and sg.gemList[1] and sg.gemList[1].gemData
			local tags = gem and gem.tags or { }
			if gem and not (tags.buff or tags.persistent or tags.aura or tags.warcry or tags.curse or tags.mark) and tried < 6 then
				tried = tried + 1
				build.mainSocketGroup = idx
				rebuild()
				local o = build.calcsTab.mainOutput or { }
				local dps = num(o.CombinedDPS) + (o.Minion and num(o.Minion.CombinedDPS) or 0)
				if dps > bestDps then best, bestDps = idx, dps end
			end
		end
		build.mainSocketGroup = best
		rebuild()
	end
	collectgarbage("collect")
	local st = currentStats()
	st.passives = #nodes
	st.unknownPassives = unknown
	st.unknownGems = unknownGems
	st.skillGroups = groups
	return st
end

-- ---------------------------------------------------------------- команди
local handlers = { }

function handlers.ping() return { pong = true } end

function handlers.stats() return currentStats() end

function handlers.load(req)
	if type(req.xml) ~= "string" or req.xml == "" then return { error = "no_xml" } end
	loadXML(req.xml, req.name)
	rebuild()
	collectgarbage("collect")
	return currentStats()
end

handlers.synth = synth

function handlers.equip(req)
	local item, err = makeItem(req.item)
	if not item then return err end
	local slot = req.slot or candidateSlots(item)[1]
	if not slot or not build.itemsTab.slots[slot] then return { error = "no_slot" } end
	equipItem(item, slot)
	local st = currentStats()
	st.slot = slot
	st.item = { name = item.name, base = item.baseName, rarity = item.rarity }
	st.unparsed = unparsedLines(item)
	return st
end

function handlers.compare(req)
	local item, err = makeItem(req.item)
	if not item then return err end
	local slots
	local eqInfo
	if req.equipped then
		local eq, eerr = makeItem(req.equipped)
		if eq then
			local eslot = req.slot or candidateSlots(eq)[1]
			if eslot then
				equipItem(eq, eslot)
				slots = { eslot }
				eqInfo = { name = eq.name, base = eq.baseName, unparsed = unparsedLines(eq) }
			end
		else
			eqInfo = { error = eerr and eerr.error or "bad_item" }
		end
	end
	slots = slots or (req.slot and { req.slot }) or candidateSlots(item)
	if #slots == 0 then return { error = "no_slot", item = { name = item.name, base = item.baseName } } end
	local calcFunc, calcBase = build.calcsTab:GetMiscCalculator()
	local best
	for _, slotName in ipairs(slots) do
		if build.itemsTab.slots[slotName] then
			local r = compareIn(item, slotName, calcFunc, calcBase)
			r.score = r.delta["CombinedDPS%"] + r.delta["TotalEHP%"]
			if not best or r.score > best.score then best = r end
		end
	end
	if not best then return { error = "no_slot" } end
	best.score = nil
	best.unparsed = unparsedLines(item)
	best.item = { name = item.name, base = item.baseName, rarity = item.rarity,
		reqLevel = item.requirements and item.requirements.level or nil }
	best.equipped = eqInfo
	best.level = build.characterLevel
	best.mainSkill = mainSkillName()
	return best
end

-- ---------------------------------------------------------------- головний цикл
send({ ready = true, version = launch.versionNumber, tree = latestTreeVersion,
	startup_ms = math.floor((os.clock() - T0) * 1000) })

for line in io.stdin:lines() do
	if line:match("^%s*{") then
		local req, _, perr = json.decode(line)
		if type(req) ~= "table" then
			send({ error = "bad_json", detail = tostring(perr) })
		else
			local h = handlers[req.cmd or ""]
			local t = os.clock()
			local ok, res
			if h then
				ok, res = xpcall(function() return h(req) end, function(e) return tostring(e) .. "\n" .. debug.traceback() end)
				if not ok then
					errln(res)
					res = { error = "exception", detail = tostring(res):sub(1, 400) }
				end
			else
				res = { error = "unknown_cmd" }
			end
			if type(res) ~= "table" then res = { result = res } end
			res.id = req.id
			res.ms = math.floor((os.clock() - t) * 1000)
			send(res)
		end
	end
end
