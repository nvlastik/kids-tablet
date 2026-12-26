-- Крупные кнопки поверх видео: касание показывает их, второе касание нажимает.
local ov = mp.create_osd_overlay("ass-events")
ov.res_x, ov.res_y = 1280, 800
local shown, hide_timer, tick, last_tap = false, nil, nil, 0
local BAR = {x1 = 70, x2 = 1210, y = 590}

local function shape(color, alpha, path)
    return string.format("{\\an7\\pos(0,0)\\bord0\\shad0\\1c&H%s&\\1a&H%s&\\p1}%s{\\p0}", color, alpha, path)
end
local function poly(...)
    local p, out = {...}, {}
    for i = 1, #p, 2 do out[#out + 1] = string.format("%s %d %d", i == 1 and "m" or "l", p[i], p[i + 1]) end
    return table.concat(out, " ")
end
local function box(x1, y1, x2, y2) return poly(x1, y1, x2, y1, x2, y2, x1, y2) end
local function circle(x, y, r)
    local k = r * 0.5523
    return string.format("m %d %d b %d %d %d %d %d %d b %d %d %d %d %d %d b %d %d %d %d %d %d b %d %d %d %d %d %d",
        x, y - r, x + k, y - r, x + r, y - k, x + r, y, x + r, y + k, x + k, y + r, x, y + r,
        x - k, y + r, x - r, y + k, x - r, y, x - r, y - k, x - k, y - r, x, y - r)
end

local buttons = {
    {x = 90, y = 705, r = 60, act = function() mp.command("stop") end,
     icon = function(x, y) return poly(x - 30, y, x + 5, y - 32, x + 5, y - 12, x + 30, y - 12, x + 30, y + 12, x + 5, y + 12, x + 5, y + 32) end},
    {x = 640, y = 705, r = 78, act = function() mp.command("cycle pause") end,
     icon = function(x, y)
        if mp.get_property_bool("pause") then return poly(x - 32, y - 52, x + 58, y, x - 32, y + 52) end
        return box(x - 42, y - 48, x - 12, y + 48) .. " " .. box(x + 12, y - 48, x + 42, y + 48)
     end},
    {x = 440, y = 705, r = 62, act = function() mp.command("seek -15 relative+keyframes") end,
     icon = function(x, y) return poly(x - 45, y, x, y - 35, x, y + 35) .. " " .. poly(x - 3, y, x + 42, y - 35, x + 42, y + 35) end},
    {x = 840, y = 705, r = 62, act = function() mp.command("seek 15 relative+keyframes") end,
     icon = function(x, y) return poly(x + 45, y, x, y - 35, x, y + 35) .. " " .. poly(x + 3, y, x - 42, y - 35, x - 42, y + 35) end},
    {x = 1065, y = 705, r = 52, act = function() mp.commandv("script-message", "kids", "quieter") end,
     icon = function(x, y) return box(x - 30, y - 7, x + 30, y + 7) end},
    {x = 1200, y = 705, r = 52, act = function() mp.commandv("script-message", "kids", "louder") end,
     icon = function(x, y) return box(x - 30, y - 7, x + 30, y + 7) .. " " .. box(x - 7, y - 30, x + 7, y + 30) end},
}

local vol_timer
local function draw()
    if not shown and not vol_timer then return end
    local out = {}
    for _, b in ipairs(shown and buttons or {}) do
        out[#out + 1] = shape("402010", "40", circle(b.x, b.y, b.r))
        out[#out + 1] = shape("FFFFFF", "00", b.icon(b.x, b.y))
    end
    local vol = mp.get_property_number("volume", 0) / 100
    out[#out + 1] = shape("FFFFFF", "90", box(340, 40, 940, 64))
    out[#out + 1] = shape("30C8FF", "00", box(340, 40, 340 + math.floor(600 * vol), 64))
    if not shown then ov.data = table.concat(out, "\n"); return ov:update() end
    local f = math.max(0, math.min(1, mp.get_property_number("percent-pos", 0) / 100))
    local x = math.floor(BAR.x1 + (BAR.x2 - BAR.x1) * f)
    out[#out + 1] = shape("FFFFFF", "90", box(BAR.x1, BAR.y - 9, BAR.x2, BAR.y + 9))
    out[#out + 1] = shape("30C8FF", "00", box(BAR.x1, BAR.y - 9, x, BAR.y + 9))
    out[#out + 1] = shape("FFFFFF", "00", circle(x, BAR.y, 24))
    ov.data = table.concat(out, "\n")
    ov:update()
end

local function hide()
    shown = false
    if tick then tick:kill() end
    ov:remove()
end
local function show()
    shown = true
    if hide_timer then hide_timer:kill() end
    hide_timer = mp.add_timeout(4, function() if not mp.get_property_bool("pause") then hide() end end)
    if tick then tick:kill() end
    tick = mp.add_periodic_timer(1, draw)
    draw()
end

local function tap()
    local now = mp.get_time()
    if now - last_tap < 0.2 then return end  -- тачскрин может прислать касание дважды
    last_tap = now
    if not shown then return show() end
    local m = mp.get_property_native("mouse-pos")
    local w, h = mp.get_osd_size()
    if not m or w == 0 then return end
    local x, y = m.x * 1280 / w, m.y * 800 / h
    for _, b in ipairs(buttons) do
        if (x - b.x) ^ 2 + (y - b.y) ^ 2 <= (b.r + 15) ^ 2 then b.act(); return show() end
    end
    if math.abs(y - BAR.y) < 50 and x > BAR.x1 - 30 and x < BAR.x2 + 30 then
        local f = math.max(0, math.min(0.99, (x - BAR.x1) / (BAR.x2 - BAR.x1)))
        mp.commandv("seek", f * 100, "absolute-percent+keyframes")
        return show()
    end
    hide()
end

mp.add_forced_key_binding("MBTN_LEFT", "tap", tap)
mp.add_forced_key_binding("MBTN_LEFT_DBL", "tap2", tap)
mp.add_forced_key_binding("SPACE", "pause", function() mp.command("cycle pause"); show() end)
mp.add_forced_key_binding("ESC", "back", function() mp.command("stop") end)
mp.observe_property("pause", "bool", function() draw() end)
local first = true
mp.observe_property("volume", "number", function()
    if first then first = false return end
    if vol_timer then vol_timer:kill() end
    vol_timer = mp.add_timeout(1.5, function() vol_timer = nil; if shown then draw() else ov:remove() end end)
    draw()
end)
mp.register_event("end-file", hide)
