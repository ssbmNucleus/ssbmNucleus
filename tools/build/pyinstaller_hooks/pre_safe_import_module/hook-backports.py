"""Expose the Zstandard wheel's namespace portion to PyInstaller's module graph."""
from pathlib import Path

from PyInstaller.utils.hooks import get_module_file_attribute


def pre_safe_import_module(api):
    # setuptools vendors a regular backports package. Its __init__ extends
    # __path__ at runtime, which static analysis does not see.
    try:
        zstd_init = get_module_file_attribute('backports.zstd')
    except ImportError:
        return
    api.append_package_path(str(Path(zstd_init).parents[1]))
