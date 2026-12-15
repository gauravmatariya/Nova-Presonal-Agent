"""Simulate two Nova accounts sharing one Windows user and LOCALAPPDATA."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


class ProfileStorageTest(unittest.TestCase):
    def test_plugins_and_caches_stay_in_profile(self):
        script = """
import os
from pathlib import Path
from types import SimpleNamespace
import sqlite3
from contextlib import closing
from modules.core.agent import CACHE_FILE
from modules.integrations import desktop_plugins as plugins
from modules.integrations.local_image_index import visual_search
from modules.security import secure_vault
from modules.agents import image_creation, video_media
home = Path(os.environ['NOVA_USER_DATA'])
assert CACHE_FILE == home / 'cache' / 'app_cache.json'
assert secure_vault._VAULT_DB_PATH == home / 'nova_vault.db'
assert secure_vault._CHROMA_DIR == home / 'nova_chroma'
assert image_creation.AssetManager.resolve_output_path(None, 'sample', 'png').parent == home / 'outputs' / 'images'
assert video_media.AssetManager.resolve_output_path(None, 'sample').parent == home / 'outputs' / 'videos'
root = home / 'example'
root.mkdir()
assert plugins.locations() == []
if home.name == 'first':
    selected = root / 'sample.txt'
    selected.write_text('fixture')
    (home / 'search-folders.txt').write_text(str(root),encoding='utf-8')
    assert plugins.locations() == [root.resolve()]
    plugins.get_active_context = lambda _: SimpleNamespace(last_selected_local_file=selected)
    plugins.bookmark('ye file yaad rakho', 'chat', None, None)
else:
    plugins.bookmark('yaad rakhi file dikhao', 'chat', None, None)
book = home / 'voice-bookmarks.sqlite3'
assert book.is_file()
with closing(sqlite3.connect(book)) as conn:
    rows = conn.execute('SELECT path FROM bookmark').fetchall()
    assert rows == ([(str(selected),)] if home.name == 'first' else [])
visual_search('example', [root], None, screenshot=True)
index = home / 'clip-v1.sqlite3'
assert index.is_file()
with closing(sqlite3.connect(index)) as conn, conn:
    assert not conn.execute('SELECT path FROM images').fetchall()
    conn.execute("INSERT INTO images(path) VALUES('fixture')")
"""
        # The search allowlist deliberately excludes Windows AppData / Temp.
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent) as scratch:
            shared = Path(scratch) / 'windows'
            shared.mkdir()
            for name in ('first','second'):
                home = Path(scratch) / name
                home.mkdir()
                subprocess.run([sys.executable, '-c', script],
                               cwd=Path(__file__).resolve().parents[1],
                               env=dict(os.environ, LOCALAPPDATA=str(shared), NOVA_USER_DATA=str(home)),
                               check=True, timeout=30)
            self.assertFalse((shared / 'Nova').exists())


if __name__ == '__main__':
    unittest.main()
