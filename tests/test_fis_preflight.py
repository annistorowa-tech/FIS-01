import os
import unittest
from textwrap import dedent
from unittest.mock import patch, MagicMock

from fis_preflight import WORKFLOW, coverage, inspect_practice


class Preflight(unittest.TestCase):
    def test_deadlines(self):
        self.assertEqual(coverage(1440), 0.125)
        self.assertEqual(coverage(1440,30), 150/1440)
        self.assertEqual(coverage(60,30), 1)
        self.assertEqual(coverage(30,180), 0)

    def test_practice_config(self):
        text = WORKFLOW.read_text()
        self.assertEqual(inspect_practice(text), (2,16,4))
        with self.assertRaises(ValueError):
            inspect_practice(text.replace("cron:", "changed:"))

    def test_practice_posts_read_only(self):
        source = dedent(WORKFLOW.read_text().split("        run: |\n",1)[1])
        scope = {}
        with patch.dict(os.environ, GITHUB_REPOSITORY="offline/test", MC="mock"):
            exec(source.split("\ntry:\n    file = api(read_url)",1)[0], scope)
            fake = MagicMock()
            fake.return_value.__enter__.return_value.read.return_value = b"{}"
            scope["urlopen"] = fake
            for suffix in ("123/", "?statuses=open", "?tournaments=bot-testing-area"):
                scope["api"](scope["mc"]+suffix)
                req = fake.call_args.args[0]
                self.assertEqual(req.get_method(), "GET")
                self.assertIsNone(req.data)
                if suffix.startswith("?statuses"):
                    self.assertIsNone(req.get_header("Authorization"))
