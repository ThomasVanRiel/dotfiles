--- DXF previewer: renders the drawing to a PNG in yazi's cache with Inkscape
--- (its bundled dxf_input extension), then shows it like an image.
local M = {}

function M:peek(job)
	local start, cache = os.clock(), ya.file_cache(job)
	if not cache then
		return
	end

	local ok, err = self:preload(job)
	if not ok or err then
		return ya.preview_widget(job, err)
	end

	ya.sleep(math.max(0, rt.preview.image_delay / 1000 + start - os.clock()))
	local _, err = ya.image_show(cache, job.area)
	ya.preview_widget(job, err)
end

function M:seek() end

function M:preload(job)
	local cache = ya.file_cache(job)
	if not cache or fs.cha(cache) then
		return true
	end

	-- Inkscape appends ".png" to the export name, so render beside the cache
	-- path and move it into place once it succeeded.
	local tmp = tostring(cache) .. ".png"
	local status, err = Command("inkscape")
		:arg({
			tostring(job.file.path or job.file.url),
			"--export-type=png",
			"--export-filename=" .. tmp,
			"--export-area-drawing",
			"--export-margin=5",
			"--export-background=white",
			"--export-width=" .. rt.preview.max_width,
		})
		:stdout(Command.NULL)
		:stderr(Command.NULL)
		:status()

	if not status then
		return true, Err("Failed to start `inkscape`, error: %s", err)
	elseif not status.success then
		return false, Err("`inkscape` exited with code %s", status.code)
	end
	return os.rename(tmp, tostring(cache)) ~= nil
end

return M
