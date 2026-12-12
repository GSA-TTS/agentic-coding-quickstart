"""Load the existing extensionless oracle and its process supervision."""

import importlib.util
import sys
from importlib.machinery import SourceFileLoader

from .release_candidate import ROOT


def load():
    name = '_acq_release_oracle'
    if name in sys.modules:
        return sys.modules[name]
    loader = SourceFileLoader(name, str(ROOT / 'scripts/qualify-backend-cell'))
    spec = importlib.util.spec_from_loader(name, loader)
    if spec is None:
        raise ValueError('cannot load reviewed host oracle')
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    try:
        loader.exec_module(module)
    except BaseException:
        del sys.modules[name]
        raise
    return module
