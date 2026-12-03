import hashlib, unittest
from unittest import mock
from kalebos import update


class UpdateTests(unittest.TestCase):
    def test_versions(self):
        self.assertGreater(update.vtuple('0.10.0'), update.vtuple('0.9.9'))

    def test_newer_and_current(self):
        rel = {'tag_name': 'v9.0.0', 'body': 'big', 'html_url': 'u', 'assets': []}
        with mock.patch.object(update, 'fetch', return_value=rel), mock.patch.object(update, 'is_live', return_value=True):
            self.assertIn('9.0.0', update.check().title)
        rel['tag_name'] = 'v0.0.1'
        with mock.patch.object(update, 'fetch', return_value=rel):
            self.assertEqual(update.check().title, 'Up to date')

    def test_install_rejects_bad_checksum(self):
        name = 'kalebos-core_9.0.0_all.deb'
        rel = {'tag_name': 'v9.0.0', 'assets': [{'name': name, 'browser_download_url': 'd'}, {'name': 'SHA256SUMS', 'browser_download_url': 's'}]}
        def fake(url, binary=False):
            if url == update.API: return rel
            return (('0' * 64 + '  ' + name).encode()) if url == 's' else b'deb'
        with mock.patch.object(update, 'fetch', fake), mock.patch.object(update, 'is_live', return_value=False):
            with self.assertRaises(Exception):
                update.install()
