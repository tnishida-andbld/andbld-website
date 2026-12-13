import importlib.util
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import xml.etree.ElementTree as ET

spec = importlib.util.spec_from_file_location("batch", Path(__file__).with_name("sync-content-batch.py"))
batch = importlib.util.module_from_spec(spec)
spec.loader.exec_module(batch)


def row(ident, slug, signature=None, **extra):
    data = dict(id=ident, type="blog", slug=slug, status="publish", parent=0, thumb=0,
                signature=signature or slug, content=slug)
    data.update(extra)
    return data


class SyncTests(unittest.TestCase):
    def test_collisions_and_updates_explicitly_held(self):
        p = batch.plan([row(1, "new"), row(2, "draft"), row(3, "renamed", "old"),
                        row(4, "changed"), row(5, "website-renewal", type="post"),
                        row(6, "child", parent=2)],
                       [row(8, "draft", status="draft"), row(9, "old"),
                        row(10, "changed", content="edited")])
        self.assertEqual([r["id"] for r in p["selected"]], [1])
        self.assertEqual(len(p["held"]), 4)
        self.assertEqual(p["different"], [("blog", "changed")])

    def test_alias_and_separate_run_are_idempotent(self):
        article = row(1, "new")
        self.assertEqual(batch.plan([article], [row(30, "new")])["selected"], [])

    def test_check_existing_and_new_articles(self):
        before = [row(1, "old")]
        selected = [row(2, "new", thumb=3)]
        batch.verify(before, before + [row(12, "new", thumb=13)], selected)
        with self.assertRaisesRegex(ValueError, "Existing"):
            batch.verify(before, [row(1, "old", content="changed")], [])
        with self.assertRaisesRegex(ValueError, "Featured"):
            batch.verify(before, before + [row(12, "new")], selected)

    def test_sanitized_wxr_removes_people_and_preserves_prefix(self):
        raw = '''<rss xmlns:wp="http://wordpress.org/export/1.2/" xmlns:dc="http://purl.org/dc/elements/1.1/"><channel>
          <wp:wxr_version>1.2</wp:wxr_version><wp:author><wp:author_email>private@example.net</wp:author_email></wp:author>
          <item><wp:post_id>2</wp:post_id><wp:post_type>blog</wp:post_type><wp:post_name>new</wp:post_name><wp:status>publish</wp:status>
          <dc:creator>person</dc:creator><wp:comment><wp:comment_author>person</wp:comment_author></wp:comment></item>
          <item><wp:post_id>3</wp:post_id><wp:post_type>attachment</wp:post_type>
          <wp:attachment_url>https://andbld.co.jp/wp-content/uploads/image.png</wp:attachment_url></item>
          </channel></rss>'''
        with TemporaryDirectory() as tmp:
            src, out = (Path(tmp) / name for name in ("raw.xml", "out.xml"))
            src.write_text(raw)
            batch.sanitize(src, out, [row(2, "new", thumb=3)])
            content = out.read_text()
            self.assertNotIn("private@example.net", content)
            self.assertNotIn("person", content)
            self.assertIn("andbld-sync", content)
            self.assertIn("<wp:wxr_version>", content)
            ET.parse(out)
            src.write_text(raw.replace("andbld.co.jp/", "another-host.example/"))
            with self.assertRaisesRegex(ValueError, "URL"):
                batch.sanitize(src, out, [row(2, "new", thumb=3)])


if __name__ == "__main__":
    unittest.main()
