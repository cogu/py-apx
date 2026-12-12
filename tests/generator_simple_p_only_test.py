import os, sys
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
import apx
import unittest
from tempfile import TemporaryDirectory

from tests.generator_test_support import GeneratorTestCase

class TestApxGenerator(GeneratorTestCase):

    def test_code_generator(self):
        node = apx.Node("TestSimpleOnlyP")
        node.append(apx.ProvidePort('PS8Port','c','=-1'))

        with TemporaryDirectory() as output_dir:
            apx.NodeGenerator().generate(output_dir, node)
            self.assert_generated_files(output_dir, node.name, '.h', '.c')

if __name__ == '__main__':
    unittest.main()
