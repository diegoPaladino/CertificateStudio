"""SQLite production ledger; explicit revisions, integrity checks, resumable batches."""
from copy import deepcopy
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import uuid
import pymupdf
from .core.renderer import render
from .models import Template
from .ornamental import COMPOSITION_VERSION, photo_data, photo_caption_data
from .photos import ALGORITHM
from .roster import file_hash, local_photo


def pdf_valid(path, pages=1):
    try:
        with pymupdf.open(path) as document:
            return len(document) == pages and all(page.get_text().strip() for page in document)
    except (OSError, RuntimeError, ValueError):
        return False


class Production:
    def __init__(self, root):
        self.root = Path(root).resolve()
        folder = self.root/'private'
        folder.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(folder/'production.sqlite3', timeout=30)
        self.db.row_factory = sqlite3.Row
        self.db.executescript('''
            CREATE TABLE IF NOT EXISTS certificates (
                id TEXT PRIMARY KEY, student_id TEXT NOT NULL, class_id TEXT NOT NULL,
                student_name TEXT NOT NULL, class_name TEXT NOT NULL, year TEXT NOT NULL,
                kind TEXT NOT NULL, template_version TEXT NOT NULL, fingerprint TEXT NOT NULL,
                generated_at TEXT NOT NULL, path TEXT NOT NULL, sha256 TEXT NOT NULL,
                status TEXT NOT NULL, revision INTEGER NOT NULL,
                UNIQUE(student_id, class_id, kind, revision));
            CREATE TABLE IF NOT EXISTS events (
                certificate_id TEXT NOT NULL, happened_at TEXT NOT NULL, action TEXT NOT NULL);
        ''')

    def close(self):
        self.db.close()

    def latest(self, roster, student, kind):
        return self.db.execute('SELECT * FROM certificates WHERE student_id=? AND class_id=? AND kind=? ORDER BY revision DESC LIMIT 1',
                               (student.id, roster.id, kind)).fetchone()

    def protected_ids(self, roster):
        rows = self.db.execute('SELECT student_id,kind FROM certificates WHERE class_id=?',(roster.id,)).fetchall()
        if any(row['kind']!='lean' for row in rows):
            return {p.id for p in roster.people}
        return {row['student_id'] for row in rows}

    def fingerprint(self, roster, student, template, data, background, adjustments):
        config = template.config
        sources = {}
        if config.get('photo_layers'):
            for person in roster.people:
                sources[person.id] = [person.name, person.role, file_hash(local_photo(self.root, person.photo))]
        fonts = {name: file_hash(template.directory/path) for name,path in config.get('fonts', {}).items()}
        content = {k:v for k,v in data.items() if k != 'recipient' and not k.startswith('_')}
        value = [config, content, roster.id, roster.name, roster.year, student.id, student.name,
                 sources, fonts, file_hash(background) if background else None, adjustments, ALGORITHM]
        if config.get('photo_layers'):
            value.append(COMPOSITION_VERSION)
        return sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()

    def state(self, roster, student, template, data, background=None, adjustments=None):
        kind = template.config.get('composition', 'lean')
        row = self.latest(roster, student, kind)
        if row is None:
            return 'pending', None
        digest = self.fingerprint(roster, student, template, data, background, adjustments)
        path = self.root/row['path']
        if row['fingerprint'] != digest:
            return 'review', row
        if not path.exists() or file_hash(path) != row['sha256'] or not pdf_valid(path):
            return 'invalid', row
        return row['status'], row

    def generate(self, roster, student, template, data, background=None, adjustments=None, reissue=False):
        if student.id not in {p.id for p in roster.students}:
            raise ValueError('Recipient must be an enrolled student')
        roster.validate(photos=bool(template.config.get('photo_layers')))
        # Lock before checking duplicates, including concurrent application sessions.
        self.db.execute('BEGIN IMMEDIATE')
        try:
            state, previous = self.state(roster, student, template, data, background, adjustments)
            if state in {'generated','printed'} and not reissue:
                self.db.rollback()
                return dict(previous), True
            if state == 'review' and not reissue:
                raise ValueError('Data or layout changed: review and explicitly reissue')
            identifier = uuid.uuid4().hex
            output = self.root/'output/production'/f'{identifier}.pdf'
            content = deepcopy(data)
            content['recipient'] = student.name
            if template.config.get('photo_layers'):
                content['_photos'] = photo_data(self.root, roster, student, template.config, adjustments)
                content['_photo_labels'] = photo_caption_data(roster,template.config)
            render(template, content, output, background)
            if not pdf_valid(output):
                raise ValueError('PDF integrity validation failed')
            digest = self.fingerprint(roster, student, template, data, background, adjustments)
            version = sha256(json.dumps(template.config, sort_keys=True).encode()).hexdigest()
            now = datetime.now(timezone.utc).isoformat()
            self.db.execute('INSERT INTO certificates VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                (identifier, student.id, roster.id, student.name, roster.name, roster.year,
                 template.config.get('composition', 'lean'), version, digest, now,
                 output.relative_to(self.root).as_posix(), file_hash(output), 'generated',
                 previous['revision']+1 if previous else 1))
            self.db.execute('INSERT INTO events VALUES (?,?,?)', (identifier, now, 'reissued' if previous else 'generated'))
            self.db.commit()
            return dict(self.latest(roster, student, template.config.get('composition','lean'))), False
        except Exception:
            self.db.rollback()
            raise

    def confirm_printed(self, identifier):
        row = self.db.execute('SELECT * FROM certificates WHERE id=?', (identifier,)).fetchone()
        if not row or not pdf_valid(self.root/row['path']) or file_hash(self.root/row['path']) != row['sha256']:
            raise ValueError('Cannot confirm an invalid PDF')
        with self.db:
            self.db.execute("UPDATE certificates SET status='printed' WHERE id=?", (identifier,))
            self.db.execute('INSERT INTO events VALUES (?,?,?)', (identifier, datetime.now(timezone.utc).isoformat(), 'printed'))

    def batch(self, roster, students, template, data, background=None, adjustments=None, pending_only=False, reissue=False):
        result = []
        seen = set()
        for student in students:
            if student.id in seen:
                continue
            seen.add(student.id)
            try:
                if pending_only:
                    row = self.latest(roster, student, template.config.get('composition','lean'))
                    if row is not None:
                        # Keep legacy record/reused metadata for callers; ignored rows never consolidate.
                        result.append({'student_id':student.id, 'record':dict(row), 'reused':True,
                                       'outcome':'ignored', 'ignored':True, 'reason':'previously-issued'})
                        continue
                row, reused = self.generate(roster, student, template, data, background, adjustments, reissue)
                result.append({'student_id':student.id, 'record':row, 'reused':reused,
                               'outcome':'reused' if reused else 'generated'})
            except Exception as exc:
                # Do not put recipient text or exception values into diagnostic logs.
                result.append({'student_id':student.id, 'error': type(exc).__name__, 'outcome':'failed',
                               'message': 'Falha na produção. Confira fotos, textos, espaço e necessidade de reemissão.'})
        return result

    def consolidate(self, results, output):
        records = {item['student_id']:item['record'] for item in results
                   if 'record' in item and not item.get('ignored') and item.get('outcome') not in {'ignored','failed'}}
        if not records:
            raise ValueError('No successful certificates to consolidate')
        output = Path(output)
        output.parent.mkdir(parents=True, exist_ok=True)
        temporary = output.with_suffix('.tmp.pdf')
        try:
            with pymupdf.open() as combined:
                for row in records.values():
                    path = self.root/row['path']
                    if file_hash(path) != row['sha256'] or not pdf_valid(path):
                        raise ValueError('Certificate integrity changed')
                    with pymupdf.open(path) as document:
                        combined.insert_pdf(document)
                combined.save(temporary)
            if not pdf_valid(temporary, len(records)):
                raise ValueError('Invalid consolidated PDF')
            temporary.replace(output)
        finally:
            if temporary.exists():
                temporary.unlink()
        return output

    def report(self, roster):
        return [dict(row) for row in self.db.execute('SELECT * FROM certificates WHERE class_id=? ORDER BY student_name, revision', (roster.id,))]
