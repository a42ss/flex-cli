"""The adapter for today's implementation, flex-cli 0.3.7.

This is the only contract-test module that imports the code under test (lcli,
flex_framework, flex_ansible or fire); every other contract test observes the
programs from the outside. Later tasks add the functions that golden-case tests call,
together with the cases that need them.
"""

import lcli

# The deliberate changes of ADR-0009 (C-NN) that this implementation has made: none,
# it's the baseline.
IMPLEMENTS: frozenset[str] = frozenset()

# The version of the implementation that this adapter drives.
VERSION: str = lcli.__version__
