import tomllib
import unittest

from ntbox.profile_settings import patch,view


class ProfileSettingsTests(unittest.TestCase):
    def test_surgical_fields_keep_comments_multiline_strings_com_and_unrelated_values(self):
        text='''# Project notes
version = 1
[application] # launching
id = """a
b""" # label
arguments = [
  "one", # arg
  'two',
]
[processes]
prefer_system32 = true # keep this
[com]
registry_discovery = true
[[com.classes]]
clsid = 'unchanged'
server = 'App/server.dll'
'''
        updated=patch(text,{'application.id':'new "quoted" label','application.arguments':['a b','line\nbreak','C:\\path'], 'processes.restricted_token':'host'})
        self.assertIn('# Project notes',updated);self.assertIn('# label',updated)
        self.assertIn('prefer_system32 = true # keep this',updated)
        self.assertEqual(tomllib.loads(text)['com'],tomllib.loads(updated)['com'])
        self.assertEqual(tomllib.loads(updated)['application']['arguments'],['a b','line\nbreak','C:\\path'])

    def test_redirect_array_tables_replaced_without_affecting_following_table(self):
        text='''version = 1
[application]
id = 'x'
[[redirects]]
source = 'C:/old'
target = 'state/old'
[[redirects]]
source = 'C:/two'
target = 'state/two'
[diagnostics]
file_trace = 'all'
'''
        rules=[{'source':'%APPDATA%/app','target':'state/new'}]
        updated=patch(text,{'redirects':rules,'diagnostics.registry_trace':'failures'})
        result=tomllib.loads(updated)
        self.assertEqual(result['redirects'],rules)
        self.assertIn('[[redirects]]',updated);self.assertNotIn('redirects = [{',updated)
        self.assertEqual(result['diagnostics'],{'file_trace':'all','registry_trace':'failures'})
        self.assertEqual(tomllib.loads(patch(text,{'redirects':[]}))['redirects'],[])

    def test_dotted_and_quoted_keys_and_noop_defaults(self):
        text='''version = 1
application.id = 'old'
["processes"]
"prefer_system32" = false
'''
        updated=patch(text,{'application.id':'new','processes.prefer_system32':True})
        self.assertEqual(tomllib.loads(updated)['application']['id'],'new')
        self.assertIn('"prefer_system32" = true',updated)
        self.assertEqual(patch(text,{'processes.restricted_token':'box','redirects':[]}),text)

    def test_invalid_type_unknown_field_and_complex_inline_layout_never_silently_rewrite(self):
        with self.assertRaises(ValueError):patch('x=1',{'storage.state':'new'})
        with self.assertRaises(ValueError):patch('x=1',{'processes.prefer_system32':1})
        with self.assertRaises(ValueError):patch('x=1',{'application.arguments':[2]})
        with self.assertRaises(ValueError):patch('application = {id="a"}',{'application.id':'b'})

    def test_triple_literal_strings_and_hash_in_value(self):
        text="[application]\nid = '''a\nb'''\narguments = [\"a#b\", \"[ ] =\"] # tail\n"
        updated=patch(text,{'application.arguments':['#new']})
        self.assertIn("id = '''a\nb'''",updated);self.assertIn('# tail',updated)
        self.assertEqual(view(tomllib.loads(updated))['application.arguments'],['#new'])
