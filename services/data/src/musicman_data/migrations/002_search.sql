-- Case- and accent-folded text the search box matches against (fold() is registered by the data service).
ALTER TABLE files ADD COLUMN search TEXT;
UPDATE files SET search = fold(concat_ws(' ', title, artist, album, album_artist, rel_path));
