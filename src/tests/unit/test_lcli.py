import unittest

import lcli
from lcli.config import Config


class TestStringMethods(unittest.TestCase):
    def test_module_variables(self):
        self.assertTrue(hasattr(lcli, "__version__"))


class TestConfigDefaults(unittest.TestCase):
    def test_config_instances_do_not_share_default_data(self) -> None:
        first = Config()
        second = Config()

        first.get_all()["value"] = "first"

        self.assertNotIn("value", second)


if __name__ == "__main__":
    unittest.main()
