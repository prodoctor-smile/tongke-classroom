import unittest

from backend.transcripts.test_archive import ArchiveTests

from .test_capture import CaptureTests
from .test_restart import MigrationTests, RestartTests


def load_tests(_loader, _standard_tests, _pattern):
    loader = unittest.TestLoader()
    loader.testMethodPrefix = "test_p3_"
    return unittest.TestSuite(loader.loadTestsFromTestCase(case)
                              for case in (CaptureTests, ArchiveTests, RestartTests, MigrationTests))


if __name__ == "__main__":
    unittest.main(verbosity=2)
