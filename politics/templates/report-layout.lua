-- Pandoc Lua filter for politics/build.py -> templates/report-template.tex
local function raw(value)
  return pandoc.RawBlock('latex', value)
end

local function tex(inlines)
  local doc = pandoc.Pandoc({pandoc.Plain(inlines)})
  local out = pandoc.write(doc, 'latex', pandoc.WriterOptions({wrap_text = 'wrap-none'}))
  return (out:gsub('%s+$', ''))
end

-- Switch punctuation/parentheses/quotes between Hangul and Latin faces per paragraph.
-- Never wrap in a TeX group {...}, because a group before a paragraph resets wrapfig's \parshape.
local function language(element)
  local hangul, letters = 0, 0
  for _, code in utf8.codes(pandoc.utils.stringify(element.content)) do
    if (code >= 0xAC00 and code <= 0xD7A3) or (code >= 0x3130 and code <= 0x318F) then
      hangul = hangul + 1
    end
    if code > 0x40 then letters = letters + 1 end
  end
  if hangul * 2 > letters then
    element.content:insert(1, pandoc.RawInline('latex', '\\koreantext{}'))
    element.content:insert(pandoc.RawInline('latex', '\\latintext{}'))
  end
  return element
end
Para, Plain, Header = language, language, language

local inner
inner = {
  Div = function(block)
    if block.classes:includes('links') then
      local out = pandoc.List()
      for _, list in ipairs(block.content) do
        for _, item in ipairs(list.t == 'BulletList' and list.content or {}) do
          out:insert(raw('\\linkline{' .. tex(pandoc.utils.blocks_to_inlines(item)) .. '}'))
        end
      end
      return out
    elseif block.classes:includes('pullquote') then
      local out = pandoc.List({raw('\\begin{pullquote}')})
      out:extend(block.content)
      out:insert(raw('\\end{pullquote}'))
      return out
    elseif block.classes:includes('gptquote') then
      local out = pandoc.List({raw('\\begin{gptquote}')})
      out:extend(block.content)
      out:insert(raw('\\end{gptquote}'))
      return out
    elseif block.classes:includes('gptprior') then
      return raw('\\gptprior{' .. tex(pandoc.utils.blocks_to_inlines(block.content)) .. '}')
    elseif block.classes:includes('gptq') then
      local sep = block.attributes.sep == '1' and '1' or '0'
      -- Join lines inside one user prompt with tight \\ (0pt extra gap)
      local parts = {}
      for _, b in ipairs(block.content) do
        if b.t == 'Para' or b.t == 'Plain' then
          parts[#parts + 1] = tex(b.content)
        end
      end
      return raw('\\gptprompt{' .. sep .. '}{' .. table.concat(parts, '\\\\\n') .. '}')
    elseif block.classes:includes('qaq') then
      local pos = block.attributes.pos or 'normal'
      local macro = '\\qaquestion'
      if pos == 'first' then
        macro = '\\firstqaquestion'
      elseif pos == 'lead' then
        macro = '\\leadqaquestion'
      elseif pos == 'cont' then
        macro = '\\qacont'
      end
      return raw(macro .. '{' .. tex(pandoc.utils.blocks_to_inlines(block.content)) .. '}')
    elseif block.classes:includes('sidelead') then
      local a = block.attributes
      local env = a.align == 'left' and 'sideimageleft' or 'sideimage'
      local out = pandoc.List({raw('\\begin{' .. env .. '}{' .. a.img .. '}{' .. a.imgw .. 'mm}')})
      out:extend(pandoc.walk_block(pandoc.Div(block.content), inner).content)
      out:insert(raw('\\end{' .. env .. '}'))
      return out
    elseif block.classes:includes('keepgroup') then
      local out = pandoc.List({raw('\\par\\noindent\\begin{minipage}{\\linewidth}\\setlength{\\parskip}{4.8pt}')})
      out:extend(pandoc.walk_block(pandoc.Div(block.content), inner).content)
      out:insert(raw('\\end{minipage}\\par'))
      return out
    elseif block.classes:includes('attrib') then
      return raw('\\attribline{' .. tex(pandoc.utils.blocks_to_inlines(block.content)) .. '}')
    end
    return nil
  end,
  BlockQuote = function(block)
    local out = pandoc.List({raw('\\begin{notequote}')})
    out:extend(block.content)
    out:insert(raw('\\end{notequote}'))
    return out
  end,
  Header = function(block)
    if block.level == 3 then
      return raw('\\innerheadA{' .. tex(block.content) .. '}')
    else
      return raw('\\innerheadB{' .. tex(block.content) .. '}')
    end
  end,
}

-- Close inter-block break points while \keepon is active.
local function glue(blocks, keeping)
  local out, first = pandoc.List(), false
  for _, block in ipairs(blocks) do
    local text = block.t == 'RawBlock' and block.text or ''
    if text:find('\\keepoff', 1, true) then
      keeping = false
    elseif keeping and not first then
      out:insert(raw('\\nobreak'))
    end
    first = false
    out:insert(block)
    if text:find('\\keepon', 1, true) then keeping, first = true, true end
  end
  return out
end

local function entry(div)
  local a = div.attributes
  local blocks = pandoc.List(div.content)
  local title, deck, meta
  if blocks[1] and blocks[1].t == 'Header' and blocks[1].level == 2 then
    title = tex(blocks:remove(1).content)
  end
  if blocks[1] and blocks[1].t == 'Div' and blocks[1].classes:includes('deck') then
    deck = tex(pandoc.utils.blocks_to_inlines(blocks:remove(1).content))
  end
  if blocks[1] and blocks[1].t == 'Div' and blocks[1].classes:includes('meta') then
    meta = tex(pandoc.utils.blocks_to_inlines(blocks:remove(1).content))
  end

  local bmode = a.breakmode or '0'
  local bmark = (a.bmark or ''):gsub('([%%#&_])', '\\%1')
  local out = pandoc.List({
    raw('\\entrystart{' .. a.need .. 'mm}{' .. div.identifier .. '}{' .. bmark .. '}{' .. bmode .. '}')
  })

  -- Cited primary-source exhibit (warm archival stone frame)
  if a.frame == 'cited' then
    local body = pandoc.walk_block(pandoc.Div(blocks), inner).content
    local box_opt = a.keep == '1' and '[breakable=false]' or ''
    out:insert(raw('\\begin{citedbox}' .. box_opt))
    out:insert(raw('\\citebadge{' .. (a.badge or 'CITED SOURCE') .. '}{' .. a.date .. '}'))
    if title then out:insert(raw('\\citetitle{' .. title .. '}')) end
    if meta then out:insert(raw('\\entrymeta{' .. meta .. '}')) end
    out:extend(body)
    out:insert(raw('\\end{citedbox}'))
    return out
  end

  -- Specimen-green epilogue dialogue (생물.md)
  if a.frame == 'green' then
    local green_inner = {}
    for k, v in pairs(inner) do green_inner[k] = v end
    green_inner.Div = function(block)
      if block.classes:includes('gptq') then
        local sep = block.attributes.sep == '1' and '1' or '0'
        local parts = {}
        for _, b in ipairs(block.content) do
          if b.t == 'Para' or b.t == 'Plain' then
            parts[#parts + 1] = tex(b.content)
          end
        end
        return raw('\\greenprompt{' .. sep .. '}{' .. table.concat(parts, '\\\\\n') .. '}')
      end
      return inner.Div(block)
    end
    green_inner.Header = function(block)
      if block.level == 3 then
        return raw('\\innerheadA{' .. tex(block.content) .. '}')
      else
        return raw('\\greensubhead{' .. tex(block.content) .. '}')
      end
    end
    local body = pandoc.walk_block(pandoc.Div(blocks), green_inner).content
    local box_opt = a.keep == '1' and '[breakable=false]' or ''
    out:insert(raw('\\begin{greenbox}' .. box_opt))
    out:insert(raw('\\renewcommand{\\qacolor}{greenq}'))
    out:insert(raw('\\greenbadge{' .. (a.badge or 'DIALOGUE WITH CHATGPT') .. '}{' .. a.date .. '}'))
    out:extend(body)
    out:insert(raw('\\end{greenbox}'))
    return out
  end

  -- Red Room epilogue dialogue (soft crimson frame, final entry only)
  if a.frame == 'red' then
    local red_inner = {}
    for k, v in pairs(inner) do red_inner[k] = v end
    red_inner.Div = function(block)
      if block.classes:includes('gptq') then
        local sep = block.attributes.sep == '1' and '1' or '0'
        local parts = {}
        for _, b in ipairs(block.content) do
          if b.t == 'Para' or b.t == 'Plain' then
            parts[#parts + 1] = tex(b.content)
          end
        end
        return raw('\\redprompt{' .. sep .. '}{' .. table.concat(parts, '\\\\\n') .. '}')
      end
      return inner.Div(block)
    end
    red_inner.Header = function(block)
      if block.level == 3 then
        return raw('\\innerheadA{' .. tex(block.content) .. '}')
      else
        return raw('\\redsubhead{' .. tex(block.content) .. '}')
      end
    end
    local body = pandoc.walk_block(pandoc.Div(blocks), red_inner).content
    local box_opt = a.keep == '1' and '[breakable=false]' or ''
    out:insert(raw('\\begin{redbox}' .. box_opt))
    out:insert(raw('\\renewcommand{\\qacolor}{redq}'))
    out:insert(raw('\\redbadge{' .. (a.badge or 'DIALOGUE WITH CHATGPT') .. '}{' .. a.date .. '}'))
    out:extend(body)
    out:insert(raw('\\end{redbox}'))
    return out
  end

  -- ChatGPT-generated piece or dialogue (cool slate-blue frame)
  if a.frame == 'gpt' then
    local gpt_inner = {}
    for k, v in pairs(inner) do gpt_inner[k] = v end
    gpt_inner.Header = function(block)
      if block.level == 3 then
        return raw('\\innerheadA{' .. tex(block.content) .. '}')
      else
        return raw('\\gptsubhead{' .. tex(block.content) .. '}')
      end
    end
    local body = pandoc.walk_block(pandoc.Div(blocks), gpt_inner).content
    local box_opt = a.keep == '1' and '[breakable=false]' or ''
    out:insert(raw('\\begin{gptbox}' .. box_opt))
    out:insert(raw('\\renewcommand{\\qacolor}{gptq}'))
    out:insert(raw('\\gptbadge{' .. (a.badge or 'CHATGPT') .. '}{' .. a.date .. '}'))
    if title then out:insert(raw('\\gpttitle{' .. title .. '}')) end
    if meta then out:insert(raw('\\entrymeta{' .. meta .. '}')) end
    out:extend(body)
    out:insert(raw('\\end{gptbox}'))
    return out
  end

  local keep = a.keep == '1' and a.mode ~= 'side'
  local body = glue(pandoc.walk_block(pandoc.Div(blocks), inner).content, keep)

  if keep then out:insert(raw('\\keepon')) end
  if title then
    out:insert(raw('\\notehead{' .. title .. '}{' .. a.date .. '}'))
  else
    local label = a.kicker or a.date
    out:insert(raw('\\datehead{' .. label .. '}'))
  end
  if deck then out:insert(raw('\\entrydeck{' .. deck .. '}')) end
  if meta then out:insert(raw('\\entrymeta{' .. meta .. '}')) end

  if a.img and a.mode == 'side' then
    out:insert(raw('\\begin{sideimage}{' .. a.img .. '}{' .. a.imgw .. 'mm}'))
    out:extend(body)
    out:insert(raw('\\end{sideimage}'))
  else
    if a.img then out:insert(raw('\\leadimage{' .. a.img .. '}{' .. a.imgw .. 'mm}')) end
    out:extend(body)
  end
  out:insert(raw('\\entryfinish'))
  return out
end

function Pandoc(doc)
  local output = pandoc.List()
  for _, block in ipairs(doc.blocks) do
    if block.t == 'Div' and block.classes:includes('entry') then
      output:extend(entry(block))
    else
      output:insert(block)
    end
  end
  doc.blocks = output
  return doc
end
