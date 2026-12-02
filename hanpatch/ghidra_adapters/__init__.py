"""Explicit platform boundary for Ghidra code-location plans."""
from hanpatch.runtime_evidence import EvidenceError

from . import gbc

_ADAPTERS = {'gbc': gbc}


def get_adapter(name):
    if not isinstance(name, str) or name not in _ADAPTERS:
        raise EvidenceError('unknown Ghidra adapter: %r' % (name,))
    return _ADAPTERS[name]
