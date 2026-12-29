-- Case- and accent-folded text the search box matches against (search_text() is registered by the data
-- service, and is what new rows use too; it works on any SQLite version).
ALTER TABLE files ADD COLUMN search TEXT;
UPDATE files SET search = search_text(title, artist, album, album_artist, rel_path);
