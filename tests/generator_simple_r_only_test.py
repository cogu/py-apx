import os, sys
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
import apx
import unittest
from tempfile import TemporaryDirectory

from tests.generator_test_support import GeneratorTestCase

class TestApxGenerator(GeneratorTestCase):

    def test_code_generator(self):
        node = apx.Node("TestSimpleOnlyR")
        node.append(apx.RequirePort('RU16Port','S','=0xffFF'))

        with TemporaryDirectory() as output_dir:
            apx.NodeGenerator().generate(output_dir, node, with_inport_synced_status_flags=False)
            self.assert_generated_files(output_dir, node.name, '.h', '.c')

if __name__ == '__main__':
    unittest.main()
