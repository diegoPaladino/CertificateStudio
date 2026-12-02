"""Private local rosters; explicit faculty roles and conservative photo matching."""
from dataclasses import dataclass, asdict
from hashlib import sha256
from pathlib import Path
import csv
import io
import json
import unicodedata
import uuid


def normalize(name):
    return ' '.join(''.join(c for c in unicodedata.normalize('NFKD', name.casefold())
                           if not unicodedata.combining(c)).split())


def discover(root):
    root = Path(root)
    folder = root / 'imagens-dos-alunos'
    return sorted((p.relative_to(root).as_posix() for p in folder.iterdir()
                   if p.is_file() and p.suffix.lower() in {'.png', '.jpg', '.jpeg'}), key=normalize) if folder.exists() else []


def import_photos(root, uploads):
    folder = Path(root) / 'imagens-dos-alunos'
    folder.mkdir(parents=True, exist_ok=True)
    from PIL import Image
    for name, content in uploads:
        name = Path(name).name
        if Path(name).suffix.lower() not in {'.png', '.jpg', '.jpeg'}:
            raise ValueError('Unsupported photograph')
        try:
            with Image.open(io.BytesIO(content)) as image:
                if image.format not in {'PNG', 'JPEG'}:
                    raise ValueError('Unsupported photograph')
                image.verify()
        except OSError as exc:
            raise ValueError('Invalid photograph') from exc
        target = folder / name
        if target.exists() and target.read_bytes() != content:
            raise ValueError('Photograph already exists; originals cannot be overwritten')
        if not target.exists():
            target.write_bytes(content)


@dataclass
class Person:
    id: str
    name: str
    role: str = 'student'
    photo: str | None = None


@dataclass
class Roster:
    id: str
    name: str
    year: str
    people: list[Person]

    @classmethod
    def create(cls, name, year):
        if not name.strip() or not str(year).strip():
            raise ValueError('Class and year are required')
        return cls(uuid.uuid4().hex, name.strip(), str(year), [])

    def add(self, name, role='student'):
        if not name.strip() or role not in {'student', 'lead', 'support'}:
            raise ValueError('Invalid name or role')
        person = Person(uuid.uuid4().hex, name.strip(), role)
        self.people.append(person)
        return person

    @property
    def students(self):
        return sorted((p for p in self.people if p.role == 'student'), key=lambda p: normalize(p.name))

    def validate(self, photos=True):
        if len([p for p in self.people if p.role == 'lead']) != 1:
            raise ValueError('Select exactly one lead teacher explicitly')
        if not self.students:
            raise ValueError('Class has no students')
        if len({p.id for p in self.people}) != len(self.people):
            raise ValueError('Duplicate person identifier')
        if len({normalize(p.name) for p in self.people}) != len(self.people):
            raise ValueError('Duplicate names require roster correction')
        if photos and any(not p.photo for p in self.people):
            raise ValueError('Missing photographs; confirm every association')
        if photos and len({p.photo for p in self.people}) != len(self.people):
            raise ValueError('A photograph is assigned to multiple people')

    def save(self, root):
        folder = Path(root) / 'private'
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / 'roster.json'
        temporary = target.with_suffix('.tmp')
        temporary.write_text(json.dumps(asdict(self), ensure_ascii=False, indent=2), encoding='utf-8')
        temporary.replace(target)

    @classmethod
    def load(cls, root):
        data = json.loads((Path(root) / 'private/roster.json').read_text(encoding='utf-8'))
        data['people'] = [Person(**p) for p in data['people']]
        return cls(**data)


def import_names(payload, extension):
    text = payload.decode('utf-8-sig')
    if extension.lower() == '.csv':
        try:
            dialect = csv.Sniffer().sniff(text, delimiters=',;\t')
        except csv.Error:
            dialect = csv.excel
        reader = csv.DictReader(io.StringIO(text), dialect=dialect)
        if not reader.fieldnames or 'name' not in reader.fieldnames:
            raise ValueError('CSV requires name and optional role columns')
        return [(r['name'].strip(), r.get('role') or 'student') for r in reader if r['name'].strip()]
    return [(line.strip(), 'student') for line in text.splitlines() if line.strip()]


def associate(roster, paths):
    """Never infer membership/role from files. Ambiguities require explicit selection."""
    index = {}
    for path in paths:
        index.setdefault(normalize(Path(path).stem), []).append(path)
    counts = {}
    for person in roster.people:
        key = normalize(person.name)
        counts[key] = counts.get(key, 0) + 1
    issues = {}
    for person in roster.people:
        matches = index.get(normalize(person.name), [])
        if counts[normalize(person.name)] > 1:
            issues[person.id] = 'duplicate'
        elif len(matches) == 1:
            if person.photo is None:
                person.photo = matches[0]
        else:
            issues[person.id] = 'ambiguous' if matches else 'missing'
    return issues


def file_hash(path):
    digest = sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def local_photo(root, relative):
    root = Path(root).resolve()
    path = (root / relative).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        raise ValueError('Photograph must be a local project file')
    return path
