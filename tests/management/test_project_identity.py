import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from ntbox.bundle import initialize
from ntbox.project_identity import new_record, read, write_new, for_output
from tools.package_manual import create


class ProjectIdentityTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root / 'source'
        (self.source / 'App').mkdir(parents=True)
        (self.source / 'App/main.exe').write_bytes(b'synthetic app')

    def test_initializer_preserves_explicit_lab_origin(self):
        project = new_record('Мой проект')
        file = self.root / 'project.json'
        write_new(file, project, portable=False)
        initialize(self.source, 'App/main.exe', 'app', project_file=file)
        result = read(self.source / '.ntbox/project.json', portable=True)
        self.assertEqual(result['project_id'], project['project_id'])
        self.assertEqual(result['name'], project['name'])

    def test_new_output_keeps_project_and_changes_build_without_touching_source(self):
        config = initialize(self.source, 'App/main.exe', 'app')
        config.write_text(config.read_text().replace('payload = "."', 'payload = "App"'))
        original = (self.source / '.ntbox/project.json').read_bytes()
        first = for_output(self.source, 'app')
        second = for_output(self.source, 'app')
        self.assertEqual(first['project_id'], second['project_id'])
        self.assertNotEqual(first['build_id'], second['build_id'])
        with patch('tools.package_manual.package'):
            result = create(config, self.root / 'output')
        actual = read(self.root / 'output/.ntbox/project.json', portable=True)
        self.assertEqual(actual['project_id'], first['project_id'])
        self.assertEqual(result['build_id'], actual['build_id'])
        self.assertEqual(original, (self.source / '.ntbox/project.json').read_bytes())
        self.assertFalse((self.root / 'output/state').exists())

    def test_foreign_explicit_project_rejected_before_output_creation(self):
        config = initialize(self.source, 'App/main.exe', 'app')
        file = self.root / 'project.json'
        write_new(file, new_record('Other'), portable=False)
        with self.assertRaisesRegex(ValueError, 'IDs differ'):
            create(config, self.root / 'output', project_file=file)
        self.assertFalse((self.root / 'output').exists())

    def test_raw_resource_input_starts_new_identity_and_invalid_input_is_rejected(self):
        a = for_output(self.source, 'Raw program')
        b = for_output(self.source, 'Raw program')
        self.assertNotEqual(a['project_id'], b['project_id'])
        file = self.root / 'invalid.json'
        record = new_record('app', portable=True)
        for field, value in [('version', True), ('version', 999), ('project_id', 'not-id'), ('build_id', None)]:
            file.write_text(json.dumps(dict(record, **{field: value})))
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                read(file, portable=True)

    def test_invalid_project_preflight_does_not_leave_partial_initialization(self):
        file = self.root / 'invalid.json'
        file.write_text('{}')
        with self.assertRaises(ValueError):
            initialize(self.source, 'App/main.exe', 'app', project_file=file)
        self.assertFalse((self.source / 'ntbox.toml').exists())
        self.assertFalse((self.source / '.ntbox').exists())
