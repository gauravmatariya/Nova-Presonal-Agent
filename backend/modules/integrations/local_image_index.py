"""Local CLIP search. No model or image is fetched at query time."""
from contextlib import closing
from functools import lru_cache
import os
from pathlib import Path
import sqlite3
import threading
import time

_lock = threading.Lock()


async def read_visible_text():
    """Read the primary display with Windows OCR, keeping the image in memory."""
    from PIL import ImageGrab
    from winrt.windows.graphics.imaging import SoftwareBitmap, BitmapPixelFormat
    from winrt.windows.media.ocr import OcrEngine
    from winrt.windows.storage.streams import DataWriter

    engine = OcrEngine.try_create_from_user_profile_languages()
    if engine is None:
        raise RuntimeError('Windows OCR language unavailable')
    with ImageGrab.grab() as capture, capture.convert('L') as gray:
        gray.thumbnail((OcrEngine.max_image_dimension, OcrEngine.max_image_dimension))
        with DataWriter() as writer:
            writer.write_bytes(gray.tobytes())
            bitmap = SoftwareBitmap.create_copy_from_buffer(
                writer.detach_buffer(), BitmapPixelFormat.GRAY8, gray.width, gray.height)
            try:
                result = await engine.recognize_async(bitmap)
                return '\n'.join(line.text for line in result.lines)
            finally:
                bitmap.close()


async def screenshot_text(path):
    from winrt.windows.media.ocr import OcrEngine
    from winrt.windows.storage import StorageFile, FileAccessMode
    from winrt.windows.graphics.imaging import BitmapDecoder
    engine = OcrEngine.try_create_from_user_profile_languages()
    if engine is None:
        raise RuntimeError('No Windows OCR language installed')
    file = await StorageFile.get_file_from_path_async(str(path))
    stream = await file.open_async(FileAccessMode.READ)
    try:
        decoder = await BitmapDecoder.create_async(stream)
        if max(decoder.pixel_width, decoder.pixel_height) > OcrEngine.max_image_dimension:
            return ''
        bitmap = await decoder.get_software_bitmap_async()
        try:
            return (await engine.recognize_async(bitmap)).text
        finally:
            bitmap.close()
    finally:
        stream.close()


@lru_cache(maxsize=1)
def models():
    from modules.system.local_compute import LocalSession
    from modules.intelligence.local_text_encoder import text_model
    folder = Path(os.getenv("NOVA_MODELS", Path(__file__).resolve().parents[3] / "models")) / 'clip-vit-base-patch32'
    text, tokenizer = text_model()
    return text, LocalSession(folder / 'vision_model_quantized.onnx', 'vision'), tokenizer


def visual_search(query, roots, stop, screenshot=False, dates=None):
    import numpy as np
    from PIL import Image, ImageOps
    from modules.desktop_plugins import IMAGES, SKIP, profile_store
    def normalized(vec):
        return vec / max(np.linalg.norm(vec), 1e-8)
    hits = []
    incomplete = False
    if not roots or not _lock.acquire(blocking=False):
        return [], True
    try:
        if screenshot:
            import re
            import asyncio
            terms = set(re.findall(r'\w+', query.casefold()))
        else:
            text, vision, tokenizer = models()
            ids = np.array([tokenizer.encode(query).ids], dtype=np.int64)
            vector = normalized(text.run(['text_embeds'], {'input_ids': ids})[0][0])
        store = profile_store()
        store.mkdir(exist_ok=True, parents=True)
        deadline = time.monotonic() + 5
        with closing(sqlite3.connect(store / 'clip-v1.sqlite3')) as db, db:
            db.execute('CREATE TABLE IF NOT EXISTS images(path TEXT PRIMARY KEY, stamp INTEGER, size INTEGER, vector BLOB)')
            if screenshot:
                db.execute('CREATE TABLE IF NOT EXISTS ocr(path TEXT PRIMARY KEY, stamp INTEGER, size INTEGER, words TEXT)')
            for root in roots:
                for folder, dirs, files in os.walk(root):
                    if time.monotonic() >= deadline or (stop and stop.is_set()):
                        return [p for _, p in sorted(hits, reverse=True)[:5]], True
                    dirs[:] = [d for d in dirs if d.lower() not in SKIP and not d.startswith(('.', '$')) and (Path(folder)/d).resolve()==Path(folder)/d]
                    for name in files:
                        p = Path(folder) / name
                        if p.suffix.lower() not in IMAGES or not p.resolve().is_relative_to(root):
                            continue
                        if time.monotonic() >= deadline or (stop and stop.is_set()):
                            return [v for _, v in sorted(hits, reverse=True)[:5]], True
                        try:
                            st = p.stat()
                            if dates and not dates[0] <= st.st_mtime < dates[1]:
                                continue
                            if screenshot:
                                row = db.execute('SELECT words FROM ocr WHERE path=? AND stamp=? AND size=?',(str(p),st.st_mtime_ns,st.st_size)).fetchone()
                                if row is None:
                                    words = asyncio.run(asyncio.wait_for(screenshot_text(p), timeout=5)).casefold()[:16000]
                                    db.execute('INSERT OR REPLACE INTO ocr VALUES(?,?,?,?)',(str(p),st.st_mtime_ns,st.st_size,words))
                                else:
                                    words = row[0]
                                if terms and all(term in words for term in terms):
                                    hits.append((1.0,p))
                                continue
                            row = db.execute('SELECT vector FROM images WHERE path=? AND stamp=? AND size=?',(str(p),st.st_mtime_ns,st.st_size)).fetchone()
                            if row:
                                embed = np.frombuffer(row[0], dtype=np.float32)
                            else:
                                with Image.open(p) as im:
                                    if im.width * im.height > 24_000_000:
                                        continue
                                    rgb = ImageOps.fit(im.convert('RGB'), (224,224), method=Image.Resampling.BICUBIC)
                                x = np.asarray(rgb, dtype=np.float32) / 255
                                x = ((x - [0.48145466,0.4578275,0.40821073]) / [0.26862954,0.26130258,0.27577711]).astype('float32')
                                embed = normalized(vision.run(['image_embeds'], {'pixel_values':x.transpose(2,0,1)[None]})[0][0])
                                db.execute('INSERT OR REPLACE INTO images VALUES(?,?,?,?)',(str(p),st.st_mtime_ns,st.st_size,embed.tobytes()))
                            score = float(vector @ embed)
                            if score >= 0.19:
                                hits.append((score,p))
                        except (OSError, ValueError, Image.DecompressionBombError):
                            continue
        return [p for _, p in sorted(hits, reverse=True)[:5]], incomplete
    finally:
        _lock.release()
