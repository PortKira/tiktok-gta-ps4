
-- TIKTOK GTA HOOK
-- stats.lua is the script Velora already runs. Gift code is appended after this.
-- dofile is only a fallback if that append is missing.
do
    local previous = onFrame
    function onFrame()
        if previous then previous() end
        if type(TikTokGift) ~= "function" and type(dofile) == "function" then
            pcall(dofile, "/data/Velora/lua/tiktok.lua")
        end
        if type(TikTokGift) == "function" then
            pcall(TikTokGift)
        end
    end
end
