-- Dossier d'exploitation de Rendevo : de la source Markdown vers Word (pandoc --lua-filter).
-- Chaque bloc de la source reçoit un style Word nommé (custom-style), mis en forme ensuite par mise-en-forme-word.py
-- selon la charte documentaire de la DSI. Le sommaire écrit à la main est remplacé par la table des matières de Word.

local ENCADRES = { bleu = "Encadré bleu", vert = "Encadré vert", jaune = "Encadré jaune", rouge = "Encadré rouge" }

local function style_bloc(div, nom)
  div.attributes["custom-style"] = nom
  return div
end

function Div(div)
  local c = div.classes
  if c:includes("sommaire") then
    -- Table des matières de Word (champ TOC), mise à jour à l'ouverture du document.
    return pandoc.RawBlock("openxml",
      '<w:p><w:pPr><w:pStyle w:val="TOC1"/></w:pPr>' ..
      '<w:r><w:fldChar w:fldCharType="begin" w:dirty="true"/></w:r>' ..
      '<w:r><w:instrText xml:space="preserve"> TOC \\o "2-2" \\h \\z \\u </w:instrText></w:r>' ..
      '<w:r><w:fldChar w:fldCharType="separate"/></w:r>' ..
      '<w:r><w:t>Clic droit, puis « Mettre à jour les champs » pour afficher le sommaire.</w:t></w:r>' ..
      '<w:r><w:fldChar w:fldCharType="end"/></w:r></w:p>')
  end
  if c:includes("garde") then
    local blocs = {}
    for _, b in ipairs(div.content) do
      if b.t == "Plain" then
        -- Le titre (entre <h1> et </h1>) : une ligne de titre par morceau séparé par <br>.
        local ligne = {}
        local function finir()
          if #ligne > 0 then
            table.insert(blocs, pandoc.Div({ pandoc.Para(ligne) }, { ["custom-style"] = "Titre principal" }))
          end
          ligne = {}
        end
        for _, element in ipairs(b.content) do
          if element.t == "RawInline" then finir() else table.insert(ligne, element) end
        end
        finir()
      elseif b.t == "Para" then
        table.insert(blocs, pandoc.Div({ b }, { ["custom-style"] = "Sous-titre" }))
      end
    end
    return blocs
  end
  if c:includes("encadre") then
    for couleur, nom in pairs(ENCADRES) do
      if c:includes(couleur) then return style_bloc(div, nom) end
    end
    return style_bloc(div, "Encadré bleu")
  end
  if c:includes("qui") then return style_bloc(div, "Qui fait quoi") end
  return nil
end

function Span(span)
  local c = span.classes
  if c:includes("vide") then span.attributes["custom-style"] = "À compléter"
  elseif c:includes("pastille") and c:includes("vert") then span.attributes["custom-style"] = "Pastille verte"
  elseif c:includes("pastille") and c:includes("rouge") then span.attributes["custom-style"] = "Pastille rouge"
  elseif c:includes("pastille") then span.attributes["custom-style"] = "Pastille orange"
  elseif c:includes("rouge") then span.attributes["custom-style"] = "Texte rouge"
  elseif c:includes("num") then span.attributes["custom-style"] = "Numéro d'étape"
  elseif c:includes("titre") then span.attributes["custom-style"] = "Titre d'encadré"
  else return nil end
  return span
end

local function lignes(texte)
  -- Le bloc devient un paragraphe (lignes séparées par des retours à la ligne), mis en forme par son style.
  local contenu = {}
  for ligne in (texte .. "\n"):gmatch("(.-)\n") do
    if #contenu > 0 then table.insert(contenu, pandoc.LineBreak()) end
    table.insert(contenu, pandoc.Code(ligne))
  end
  return pandoc.Para(contenu)
end

function CodeBlock(bloc)
  local style = bloc.classes:includes("sortie") and "Résultat à l'écran" or "Commande"
  return pandoc.Div({ lignes(bloc.text) }, { ["custom-style"] = style })
end

