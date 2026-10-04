import sys

# Dependencies with loose Python files must not add caches to the signed bundle.
# A runtime hook runs before those dependencies or the desktop entry point load.
sys.dont_write_bytecode = True
