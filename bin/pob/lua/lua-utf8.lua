-- Заглушка нативного модуля luautf8 для PoB без GUI.
-- PoB використовує його лише для форматування чисел (роздільники тисяч — ASCII) і в полях вводу GUI.
local u = {}
u.reverse, u.gsub, u.sub, u.match, u.len = string.reverse, string.gsub, string.sub, string.match, string.len
u.lower, u.upper, u.byte, u.char, u.format, u.rep = string.lower, string.upper, string.byte, string.char, string.format, string.rep
u.gmatch = string.gmatch
u.charpattern = "[%z\1-\127\194-\244][\128-\191]*"
function u.find(s, p, init, plain) return string.find(s, p, init, plain and true or nil) end
function u.next(s, i, dir)
	i = (i or 0) + ((dir or 1) < 0 and -1 or 1)
	if i < 1 or i > #s then return nil end
	return i, string.byte(s, i)
end
return u
