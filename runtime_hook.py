import sys

def _pre_import_numpy():
    import numpy
    sys.modules['numpy'] = numpy

_pre_import_numpy()