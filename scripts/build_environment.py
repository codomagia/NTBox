"""Configure the Zig cache for builds inside an NTBox workspace."""
import os


def configure_zig_cache(checkout):
    for workspace in checkout.parents:
        if (workspace / 'Lab').is_dir() and (workspace / 'Portables').is_dir():
            cache = workspace / '.cache' / 'zig'
            os.environ.setdefault('ZIG_GLOBAL_CACHE_DIR', str(cache / 'global'))
            os.environ.setdefault('ZIG_LOCAL_CACHE_DIR', str(cache / 'local'))
            return
