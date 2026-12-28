-- TikTok GTA gifts. Velora stats.lua calls TikTokGift every frame.
-- Commands arrive in /data/Velora/tiktok.cmd. PortKira keeps /data/Velora/spunky.cmd.

local CMD = "/data/Velora/tiktok.cmd"
local ACK = "/data/Velora/tiktok.ack"
local MARKER = 1073741824
-- File access on the frame loop stalls the game and crashes it after a while.
-- Read the command file rarely, and write the ack only when a command arrives.
local POLL_FRAMES = 60

local count = 0
local last = 0
local beat = 0
local frames = 30
local ready = false

local ghostUntil = 0
local darkUntil = 0
local clock = 0

local function trim(s)
    if not s then return "" end
    s = tostring(s):gsub("%z", "")
    return (s:gsub("^%s+", ""):gsub("%s+$", ""))
end

local function readFile(path)
    local ok, raw = pcall(function() return Velora.ReadFile(path) end)
    if not ok then return "" end
    return trim(raw)
end

local function writeFile(path, text)
    pcall(function() Velora.WriteFile(path, text) end)
end

local function say(text)
    pcall(function() Velora.Print(text) end)
end

local function xyz(value, b, c)
    if type(value) == "table" then
        return value.x or value[1] or 0, value.y or value[2] or 0, value.z or value[3] or 0
    end
    return value or 0, b or 0, c or 0
end

local function ped()
    return Native.PLAYER_PED_ID()
end

local function player()
    return Native.PLAYER_ID()
end

local function pos()
    return xyz(Native.GET_ENTITY_COORDS(ped(), true))
end

local function offset(dx, dy, dz)
    return xyz(Native.GET_OFFSET_FROM_ENTITY_IN_WORLD_COORDS(ped(), dx, dy, dz))
end

local function ride()
    local me = ped()
    if Native.IS_PED_IN_ANY_VEHICLE(me, false) then
        local veh = Native.GET_VEHICLE_PED_IS_IN(me, false)
        if veh and veh ~= 0 then return veh end
    end
    return me
end

local function hash(name)
    return Native.GET_HASH_KEY(name)
end

local pendingCar = nil

local function request(model)
    Native.REQUEST_MODEL(model)
    local n = 0
    while not Native.HAS_MODEL_LOADED(model) and n < 80 do
        n = n + 1
    end
    return Native.HAS_MODEL_LOADED(model)
end

local function pick(list)
    return list[math.random(1, #list)]
end

local function loadState()
    local raw = readFile(ACK)
    local c, v = raw:match("^TG1%s+gta%s+(%d+)%s+(%d+)")
    if c then count = tonumber(c) or 0 end
    if v then last = tonumber(v) or 0 end
end

local function writeAck()
    writeFile(ACK, string.format("TG1 gta %d %d %d\n", count, last, beat))
end

local function warp(x, y, z)
    Native.SET_ENTITY_COORDS(ride(), x, y, z, false, false, false, true)
end

local function placeCar(name, model, putInside, far)
    local x, y, z = offset(3.2, 5.5, 0.6)
    if far then x, y, z = offset(0.0, 14.0, 1.0) end
    local heading = Native.GET_ENTITY_HEADING(ped())
    local veh = Native.CREATE_VEHICLE(model, x, y, z, heading, true, false)
    if veh and veh ~= 0 then
        Native.SET_VEHICLE_ON_GROUND_PROPERLY(veh, 5.0)
        Native.SET_VEHICLE_ENGINE_ON(veh, true, true, false)
        if putInside then
            Native.SET_PED_INTO_VEHICLE(ped(), veh, -1)
            say("~g~" .. name .. " is yours.")
        else
            say("~g~" .. name .. " is beside you.")
        end
    else
        say("~r~The car did not spawn.")
    end
    Native.SET_MODEL_AS_NO_LONGER_NEEDED(model)
end

local function spawnCar(name, putInside, far)
    local model = hash(name)
    if not Native.IS_MODEL_IN_CDIMAGE(model) or not Native.IS_MODEL_A_VEHICLE(model) then
        say("~r~That car is not on this game.")
        return
    end
    Native.REQUEST_MODEL(model)
    if Native.HAS_MODEL_LOADED(model) then
        placeCar(name, model, putInside, far)
        return
    end
    pendingCar = {name = name, model = model, inside = putInside, far = far, tries = 0}
    say("~y~Loading " .. name .. ".")
end

local function tickCar()
    if not pendingCar then return end
    pendingCar.tries = pendingCar.tries + 1
    Native.REQUEST_MODEL(pendingCar.model)
    if Native.HAS_MODEL_LOADED(pendingCar.model) then
        local job = pendingCar
        pendingCar = nil
        placeCar(job.name, job.model, job.inside, job.far)
    elseif pendingCar.tries > 240 then
        say("~r~That car did not load.")
        pendingCar = nil
    end
end

local function spawnPedAt(name, dx, dy, hostile)
    local model = hash(name)
    if not request(model) then return 0 end
    local x, y, z = offset(dx, dy, 0.0)
    local made = Native.CREATE_PED(1, model, x, y, z, 0.0, true, false)
    Native.SET_MODEL_AS_NO_LONGER_NEEDED(model)
    if not made or made == 0 then return 0 end
    Native.SET_ENTITY_AS_MISSION_ENTITY(made, true, true)
    if hostile then
        Native.SET_PED_COMBAT_ATTRIBUTES(made, 46, true)
        Native.SET_PED_COMBAT_ATTRIBUTES(made, 5, true)
        Native.TASK_COMBAT_PED(made, ped(), 0, 16)
        Native.SET_PED_KEEP_TASK(made, true)
    end
    return made
end

-- Bosses and creatures that hunt the player. Models load across frames.
local Foes = {queue = {}, live = {}, nextCheck = 0, max = 24}

function Foes.model(kind)
    for i = 1, #kind.models do
        local model = hash(kind.models[i])
        if Native.IS_MODEL_IN_CDIMAGE(model) then return model end
    end
    return nil
end

function Foes.hunt(foe)
    local me = ped()
    Native.TASK_COMBAT_PED(foe, me, 0, 16)
    Native.SET_PED_KEEP_TASK(foe, true)
end

function Foes.release(foe)
    if Native.DOES_ENTITY_EXIST(foe) then
        Native.SET_ENTITY_AS_MISSION_ENTITY(foe, false, false)
    end
end

function Foes.make(kind, model, index, total)
    local me = ped()
    local angle = (index / total) * 6.2832 + math.random() * 0.6
    local dist = kind.dist + math.random() * 3.0
    local x, y, z = offset(math.cos(angle) * dist, math.sin(angle) * dist, 0.0)
    local heading = Native.GET_ENTITY_HEADING(me)
    local foe = Native.CREATE_PED(1, model, x, y, z, heading, true, false)
    if not foe or foe == 0 then return end
    Native.SET_ENTITY_AS_MISSION_ENTITY(foe, true, true)
    Native.SET_PED_DEFAULT_COMPONENT_VARIATION(foe)

    local hate = hash("HATE_PLAYER")
    local mine = Native.GET_PED_RELATIONSHIP_GROUP_HASH(me)
    Native.SET_PED_RELATIONSHIP_GROUP_HASH(foe, hate)
    Native.SET_RELATIONSHIP_BETWEEN_GROUPS(5, hate, mine)
    Native.SET_RELATIONSHIP_BETWEEN_GROUPS(0, hate, hate)
    Native.SET_PED_AS_ENEMY(foe, true)

    Native.SET_ENTITY_MAX_HEALTH(foe, kind.health)
    Native.SET_PED_MAX_HEALTH(foe, kind.health)
    Native.SET_ENTITY_HEALTH(foe, kind.health, 0)
    Native.SET_PED_ARMOUR(foe, kind.armour or 0)

    if kind.weapons then
        local weapon = hash(pick(kind.weapons))
        Native.GIVE_WEAPON_TO_PED(foe, weapon, 9999, false, true)
        Native.SET_CURRENT_PED_WEAPON(foe, weapon, true)
        Native.SET_PED_DROPS_WEAPONS_WHEN_DEAD(foe, kind.drops == true)
    end

    Native.SET_PED_COMBAT_ATTRIBUTES(foe, 46, true)
    Native.SET_PED_COMBAT_ATTRIBUTES(foe, 5, true)
    Native.SET_PED_COMBAT_ATTRIBUTES(foe, 58, true)
    Native.SET_PED_COMBAT_ATTRIBUTES(foe, 0, kind.cover == true)
    Native.SET_PED_COMBAT_ABILITY(foe, 2)
    Native.SET_PED_COMBAT_MOVEMENT(foe, kind.rush and 3 or 2)
    Native.SET_PED_COMBAT_RANGE(foe, kind.range or 1)
    Native.SET_PED_ACCURACY(foe, kind.accuracy or 20)
    Native.SET_PED_FLEE_ATTRIBUTES(foe, 0, false)
    Native.SET_PED_ALERTNESS(foe, 3)
    Native.SET_PED_SEEING_RANGE(foe, 150.0)
    Native.SET_PED_HEARING_RANGE(foe, 150.0)
    Native.SET_PED_CAN_EVASIVE_DIVE(foe, false)
    Native.SET_BLOCKING_OF_NON_TEMPORARY_EVENTS(foe, true)

    if kind.boss then
        Native.SET_PED_SUFFERS_CRITICAL_HITS(foe, false)
        Native.SET_PED_CAN_RAGDOLL(foe, false)
        Native.SET_PED_CAN_RAGDOLL_FROM_PLAYER_IMPACT(foe, false)
        Native.SET_PED_SHOOT_RATE(foe, 300)
        Native.SET_PED_FIRING_PATTERN(foe, hash("FIRING_PATTERN_FULL_AUTO"))
        local blip = Native.ADD_BLIP_FOR_ENTITY(foe)
        if blip and blip ~= 0 then
            Native.SET_BLIP_COLOUR(blip, 1)
            Native.SET_BLIP_SCALE(blip, 1.2)
        end
    end

    Foes.hunt(foe)
    Foes.live[#Foes.live + 1] = {ped = foe, born = clock, boss = kind.boss}
    while #Foes.live > Foes.max do
        local old = table.remove(Foes.live, 1)
        if Native.DOES_ENTITY_EXIST(old.ped) then
            Native.SET_ENTITY_HEALTH(old.ped, 0, 0)
        end
        Foes.release(old.ped)
    end
end

function Foes.send(kind)
    local model = Foes.model(kind)
    if not model then
        say("~r~That enemy is not on this game.")
        return
    end
    Native.REQUEST_MODEL(model)
    Foes.queue[#Foes.queue + 1] = {kind = kind, model = model, tries = 0}
    say(kind.line)
end

function Foes.tick()
    local i = 1
    while i <= #Foes.queue do
        local job = Foes.queue[i]
        job.tries = job.tries + 1
        Native.REQUEST_MODEL(job.model)
        if Native.HAS_MODEL_LOADED(job.model) then
            table.remove(Foes.queue, i)
            for n = 1, job.kind.count do
                Foes.make(job.kind, job.model, n, job.kind.count)
            end
            Native.SET_MODEL_AS_NO_LONGER_NEEDED(job.model)
        elseif job.tries > 240 then
            table.remove(Foes.queue, i)
            say("~r~That enemy did not load.")
        else
            i = i + 1
        end
    end

    if clock < Foes.nextCheck or #Foes.live == 0 then return end
    Foes.nextCheck = clock + 2
    local me = ped()
    local mx, my = pos()
    local kept = {}
    for n = 1, #Foes.live do
        local entry = Foes.live[n]
        local foe = entry.ped
        if Native.DOES_ENTITY_EXIST(foe) then
            local fx, fy = xyz(Native.GET_ENTITY_COORDS(foe, true))
            local dx, dy = fx - mx, fy - my
            if Native.IS_ENTITY_DEAD(foe, true) then
                if entry.boss then say("~g~Boss down.") end
                Foes.release(foe)
            elseif dx * dx + dy * dy > 40000 or clock - entry.born > 180 then
                Native.SET_ENTITY_HEALTH(foe, 0, 0)
                Foes.release(foe)
            else
                if not Native.IS_PED_IN_COMBAT(foe, me) then Foes.hunt(foe) end
                kept[#kept + 1] = entry
            end
        end
    end
    Foes.live = kept
end

Foes.juggernaut = {
    models = {"u_m_y_juggernaut_01", "s_m_y_blackops_01"}, count = 1, dist = 16.0,
    health = 3000, armour = 200, weapons = {"WEAPON_MINIGUN"}, drops = true,
    accuracy = 15, range = 1, boss = true, line = "~r~A juggernaut boss is coming for you.",
}
Foes.imporage = {
    models = {"u_m_y_imporage", "u_m_y_rsranger_01", "s_m_y_swat_01"}, count = 1, dist = 16.0,
    health = 2500, armour = 200, weapons = {"WEAPON_ASSAULTSHOTGUN"}, drops = true,
    accuracy = 30, range = 0, rush = true, boss = true, line = "~r~Impotent Rage is charging you with an assault shotgun.",
}
Foes.zombies = {
    models = {"u_m_y_zombie_01", "a_m_m_tramp_01"}, count = 6, dist = 10.0,
    health = 250, weapons = {"WEAPON_KNIFE", "WEAPON_BAT", "WEAPON_CROWBAR", "WEAPON_HAMMER"},
    rush = true, range = 0, line = "~o~A zombie horde is closing in.",
}
Foes.lions = {
    models = {"a_c_mtlion", "a_c_rottweiler"}, count = 3, dist = 12.0,
    health = 300, rush = true, range = 0,
    line = "~o~Mountain lions are hunting you.",
}
Foes.aliens = {
    models = {"s_m_m_movalien_01", "s_m_m_movspace_01"}, count = 4, dist = 14.0,
    health = 400, armour = 50, weapons = {"WEAPON_APPISTOL", "WEAPON_MICROSMG"},
    accuracy = 25, range = 1, cover = true, line = "~p~Aliens have landed and want you.",
}

local function giveGun(name, ammo)
    local weapon = hash(name)
    Native.GIVE_WEAPON_TO_PED(ped(), weapon, ammo or 200, false, true)
    Native.SET_CURRENT_PED_WEAPON(ped(), weapon, true)
end

local function addStars(n)
    Native.SET_MAX_WANTED_LEVEL(5)
    local now = Native.GET_PLAYER_WANTED_LEVEL(player()) or 0
    local want = now + n
    if want > 5 then want = 5 end
    Native.SET_PLAYER_WANTED_LEVEL(player(), want, false)
    Native.SET_PLAYER_WANTED_LEVEL_NOW(player(), false)
end

local SPOTS = {
    {-215.0, -910.0, 31.2, "Legion Square"},
    {-1037.0, -2737.0, 20.2, "the airport"},
    {-1490.0, -1200.0, 2.8, "Del Perro beach"},
    {-75.0, -818.0, 326.2, "Maze Bank"},
    {450.0, 5566.0, 806.2, "Chiliad"},
    {1961.0, 3740.0, 32.3, "Sandy Shores"},
    {-275.0, 6635.0, 7.4, "Paleto Bay"},
    {726.0, 1196.0, 326.3, "the Vinewood sign"},
    {-438.0, 1076.0, 352.4, "the observatory"},
    {120.0, -620.0, 206.0, "a downtown roof"},
}

local CARS = {"adder", "zentorno", "entityxf", "infernus", "vacca", "bullet", "cheetah", "banshee", "comet2", "feltzer2", "buffalo", "bati", "sanchez", "akuma"}
local GUNS = {"WEAPON_COMBATMG", "WEAPON_PUMPSHOTGUN", "WEAPON_MICROSMG", "WEAPON_SNIPERRIFLE", "WEAPON_GRENADELAUNCHER", "WEAPON_STICKYBOMB", "WEAPON_ASSAULTRIFLE"}

local function giftRose()
    spawnCar(pick(CARS), false)
end

local function giftGG()
    addStars(2)
    say("~o~Two stars. Cops are coming.")
end

local function giftHeart()
    Native.SET_ENTITY_HEALTH(ped(), 200, 0)
    Native.SET_PED_ARMOUR(ped(), 100)
    say("~g~Healed up.")
end

local function giftDoughnut()
    Native.REMOVE_ALL_PED_WEAPONS(ped(), true)
    say("~y~Weapons gone.")
end

local function giftFinger()
    giveGun("WEAPON_MINIGUN", 400)
    say("~g~Minigun.")
end

local function giftGalaxy()
    local spot = pick(SPOTS)
    warp(spot[1], spot[2], spot[3])
    say("~b~Warped to " .. spot[4] .. ".")
end

local function giftPerk()
    Foes.send(Foes.juggernaut)
end

local function giftBonus()
    local rides = {"rhino", "buzzard", "insurgent", "savage", "crusader", "valkyrie", "annihilator"}
    spawnCar(pick(rides), false, true)
end

local function giftRevive()
    Foes.send(Foes.zombies)
end

local function giftAmmo()
    local weapon = Native.GET_SELECTED_PED_WEAPON(ped())
    if weapon and weapon ~= 0 then
        Native.SET_PED_AMMO(ped(), weapon, 250, false)
    end
    say("~g~Ammo topped up.")
end

local function giftKillall()
    local model = hash("police")
    if request(model) then
        local x, y, z = offset(8.0, 16.0, 0.4)
        local veh = Native.CREATE_VEHICLE(model, x, y, z, Native.GET_ENTITY_HEADING(ped()), true, false)
        if veh and veh ~= 0 then
            Native.SET_VEHICLE_ON_GROUND_PROPERLY(veh, 5.0)
        end
        Native.SET_MODEL_AS_NO_LONGER_NEEDED(model)
    end
    spawnPedAt("s_m_y_cop_01", 7.0, 10.0, true)
    spawnPedAt("s_m_y_cop_01", -7.0, 11.0, true)
    addStars(3)
    say("~r~A cruiser just rolled up.")
end

local function giftThief()
    Foes.send(Foes.imporage)
end

local function giftTeleport()
    local spot = pick(SPOTS)
    warp(spot[1], spot[2], spot[3])
    say("~b~Dropped at " .. spot[4] .. ".")
end

local function giftTax()
    local me = ped()
    if Native.IS_PED_IN_ANY_VEHICLE(me, false) then
        local veh = Native.GET_VEHICLE_PED_IS_IN(me, false)
        Native.EXPLODE_VEHICLE(veh, true, false)
        say("~r~There goes the ride.")
    else
        local x, y, z = offset(0.0, 8.0, 0.0)
        Native.ADD_EXPLOSION(x, y, z, 7, 1.0, true, false, 1.0, false)
        say("~r~The street just popped.")
    end
end

local function giftEmpty()
    local weapon = Native.GET_SELECTED_PED_WEAPON(ped())
    if weapon and weapon ~= 0 then
        Native.SET_PED_AMMO(ped(), weapon, 0, false)
    end
    say("~y~Magazine empty.")
end

local function giftFlash()
    Native.SET_WEATHER_TYPE_NOW_PERSIST("THUNDER")
    say("~b~Storm rolling in.")
end

local function giftBlackout()
    darkUntil = clock + 12
    Native.SET_CLOCK_TIME(0, 0, 0)
    Native.SET_ARTIFICIAL_LIGHTS_STATE(true)
    Native.SET_WEATHER_TYPE_NOW_PERSIST("FOGGY")
    say("~b~Lights out.")
end

local function giftDrunk()
    Foes.send(Foes.lions)
end

local function giftTwister()
    local ent = ride()
    Native.SET_ENTITY_VELOCITY(ent, 0.0, 0.0, 38.0)
    say("~b~Up you go.")
end

local function giftFakeout()
    Foes.send(Foes.aliens)
end

local function giftSwap()
    spawnCar(pick(CARS), true)
end

local function giftButter()
    warp(-1490.0, -1200.0, 2.8)
    say("~b~Beach drop.")
end

local function giftGunswap()
    local gun = pick(GUNS)
    giveGun(gun, 180)
    say("~g~New gun.")
end

local function giftCrawlers()
    spawnPedAt("a_c_rottweiler", 4.0, 6.0, true)
    spawnPedAt("a_c_rottweiler", -4.0, 6.5, true)
    spawnPedAt("a_c_chop", 0.0, 8.0, true)
    say("~o~Dogs.")
end

local function giftSkin()
    ghostUntil = clock + 8
    Native.SET_ENTITY_VISIBLE(ped(), false, false)
    say("~b~Gone for 8 seconds.")
end

local function giftJump()
    spawnPedAt("s_m_y_clown_01", 0.0, 3.2, false)
    say("~p~Someone is right in front of you.")
end

local function giftRaygun()
    giveGun("WEAPON_RPG", 8)
    say("~g~RPG.")
end

local function giftYeet()
    local ent = ride()
    Native.APPLY_FORCE_TO_ENTITY(ent, 1, 0.0, 0.0, 80.0, 0.0, 0.0, 0.0, 0, true, true, true, false, true)
    Native.SET_ENTITY_VELOCITY(ent, 0.0, 18.0, 28.0)
    say("~o~Yeeted.")
end

local function giftGlass()
    Native.SET_PLAYER_WANTED_LEVEL(player(), 0, false)
    Native.CLEAR_PLAYER_WANTED_LEVEL(player())
    say("~g~Wanted level cleared.")
end

local function giftBodyguard()
    local guard = spawnPedAt("s_m_m_highsec_01", 2.4, 2.8, false)
    if guard ~= 0 then
        Native.GIVE_WEAPON_TO_PED(guard, hash("WEAPON_CARBINERIFLE"), 200, false, true)
        say("~g~Bodyguard on you.")
    end
end

local function giftDown()
    Native.SET_PED_TO_RAGDOLL(ped(), 5000, 5000, 0, false, false, false)
    say("~y~Down.")
end

local function giftGhost()
    ghostUntil = clock + 8
    Native.SET_ENTITY_VISIBLE(ped(), false, false)
    say("~b~Ghost.")
end

local function giftHorde()
    local spots = {{6.0, 7.0}, {-6.0, 7.5}, {8.0, -4.0}, {-8.0, -3.5}, {0.0, 10.0}}
    for i = 1, #spots do
        spawnPedAt("g_m_y_lost_01", spots[i][1], spots[i][2], true)
    end
    say("~r~Lost MC just noticed you.")
end

local function giftCrown()
    Native.SET_MAX_WANTED_LEVEL(5)
    Native.SET_PLAYER_WANTED_LEVEL(player(), 5, false)
    Native.SET_PLAYER_WANTED_LEVEL_NOW(player(), false)
    say("~r~Five stars.")
end

local function giftShades()
    local x, y, z = offset(0.0, 10.0, 0.0)
    Native.ADD_EXPLOSION(x, y, z, 29, 0.4, true, false, 0.6, true)
    say("~o~Flashbang down the street.")
end

local RUN = {
    giftRose, giftGG, giftHeart, giftDoughnut, giftFinger, giftGalaxy,
    giftPerk, giftBonus, giftRevive, giftAmmo, giftKillall, giftThief,
    giftTeleport, giftTax, giftEmpty, giftFlash, giftBlackout, giftDrunk,
    giftTwister, giftFakeout, giftSwap, giftButter, giftGunswap, giftCrawlers,
    giftSkin, giftJump, giftRaygun, giftYeet, giftGlass, giftBodyguard,
    giftDown, giftGhost, giftHorde, giftCrown, giftShades,
}

local function tick()
    clock = clock + 0.016
    if ghostUntil > 0 and clock >= ghostUntil then
        ghostUntil = 0
        Native.SET_ENTITY_VISIBLE(ped(), true, false)
    end
    if darkUntil > 0 and clock >= darkUntil then
        darkUntil = 0
        Native.SET_ARTIFICIAL_LIGHTS_STATE(false)
        Native.SET_WEATHER_TYPE_NOW_PERSIST("CLEAR")
    end
end

local function readCommand()
    local raw = readFile(CMD)
    local digits = raw:match("^(%d+)!$")
    return digits and tonumber(digits) or 0
end

function TikTokGift()
    if not ready then
        ready = true
        loadState()
        writeAck()
        math.randomseed(count + last % 100000 + 17)
        say("~g~TikTok GTA gifts are live.")
    end
    if Native ~= nil then
        tick()
        if pendingCar then tickCar() end
        if #Foes.queue > 0 or #Foes.live > 0 then pcall(Foes.tick) end
    end
    beat = beat + 1
    frames = frames + 1
    if frames < POLL_FRAMES then return end
    frames = 0
    local value = readCommand()
    if value >= MARKER and value ~= last then
        local code = value % 64
        local fn = RUN[code]
        if fn and Native ~= nil then
            local ok = pcall(fn)
            if not ok then say("~r~Gift failed.") end
        end
        count = count + 1
        last = value
        writeAck()
    end
end
