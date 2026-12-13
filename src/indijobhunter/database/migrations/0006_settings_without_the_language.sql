-- The interface is in English only, so the language it was shown in is a setting no longer
-- (`language`, "en" or "fr"; docs/decisions.md, "English only"). The settings stored lose it and
-- keep every other value, as the settings' model refuses a field it does not know.
update app.settings
set overrides = overrides - 'language'
where overrides ? 'language';
