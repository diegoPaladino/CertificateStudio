"""Local artwork discovery; filenames and project-relative paths are preserved."""
from pathlib import Path
from hashlib import sha256
from functools import lru_cache
from io import BytesIO
from PIL import Image


def discover_backgrounds(root: Path) -> tuple[Path, ...]:
    folder = Path(root) / 'backgrounds'
    if not folder.is_dir():
        return ()
    return tuple(p.relative_to(root) for p in sorted(folder.iterdir(), key=lambda p: p.name)
                 if p.is_file() and not p.is_symlink() and p.suffix.lower() in {'.png', '.jpg', '.jpeg'})


def background_id(content: bytes) -> str:
    return sha256(content).hexdigest()


@lru_cache(maxsize=12)
def _read_cached(path: str, modified: int, size: int) -> bytes:
    return Path(path).read_bytes()


def read_background(path: Path) -> bytes:
    stat = path.stat()
    return _read_cached(str(path.resolve()), stat.st_mtime_ns, stat.st_size)


def import_backgrounds(root: Path, uploads) -> tuple[Path, ...]:
    """Import (filename, bytes) pairs without replacing any different artwork."""
    folder = Path(root) / 'backgrounds'
    folder.mkdir(parents=True, exist_ok=True)
    result = []
    for filename, content in uploads:
        name = Path(filename.replace('\\', '/')).name
        original = Path(name)
        if original.suffix.lower() not in {'.png', '.jpg', '.jpeg'}:
            raise ValueError('Background must be PNG or JPEG')
        with Image.open(BytesIO(content)) as image:
            if image.format not in {'PNG', 'JPEG'}:
                raise ValueError('Background must be PNG or JPEG')
            image.verify()
        target = folder / name
        index = 0
        while True:
            if target.is_symlink():
                raise ValueError('Background symlinks are not supported')
            if target.exists():
                if target.is_file() and target.read_bytes() == content:
                    break
                index += 1
                suffix = background_id(content)[:12] + (f'_{index}' if index > 1 else '')
                target = folder / f'{original.stem}__{suffix}{original.suffix}'
                continue
            try:
                with target.open('xb') as stream:
                    stream.write(content)
                break
            except FileExistsError:
                continue
        result.append(target.relative_to(root))
    return tuple(result)
