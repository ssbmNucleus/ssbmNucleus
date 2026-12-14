"""
The computers Nucleus Unlocked runs on, and what differs between them: which signed feed Play
reads, what the client package and its programs are called, and whether installed files need
their executable bit set.

Every rule that depends on the computer takes one of these as a value (``platform=``), never
``sys.platform`` read inside the rule, so each is tested on any host. ``current()`` is the one
place the running computer is asked.

Each platform has its own feed file and its own folder on the release server::

    https://releases.ssbmnucleus.net/client/windows/latest.json    platforms["windows-x86_64"]
    https://releases.ssbmnucleus.net/client/linux/latest.json      platforms["linux-x86_64"]
    https://releases.ssbmnucleus.net/client/mac/latest.json        platforms["mac-arm64"]

so one platform's client is published, versioned and withdrawn without touching the other
feed, and a feed signed for one platform is refused by the other (its platform key is missing and
its addresses are under the other folder). docs/dev/PLAY_CLIENT_FEED.md has the reasons.
"""

import os
import platform as system_platform
import re
import sys
from dataclasses import dataclass

from core.gates import mac_play_error

RELEASES_HOST = 'releases.ssbmnucleus.net'
CLIENT_ROOT = '/client/'
FEED_FILE = 'latest.json'


@dataclass(frozen=True)
class ClientPlatform:
    key: str                  # the feed's platforms key, and the sidecar's "platform" where it says one
    label: str                # 'Windows', 'Linux', 'macOS': for sentences
    feed_dir: str             # the folder under /client/ on the release server
    package_suffix: str       # NucleusClient-<version>-<suffix>: the folder, the ZIP and the sidecar
    source_exe: str           # the Source Port program, started by this exact name
    game_library: str         # the package-relative path to the game library
    posix: bool               # POSIX paths and file modes (executable bits are set on install)
    fighter_plugins: bool     # the game loads separately built .mufighter plugins
    sidecar_names_platform: bool   # the sidecar must say "platform": key (Windows sidecars predate the field)
    resources: str = ''       # directory containing Sys and SysPlayback, relative to the package root

    @property
    def path_prefix(self) -> str:
        return f'{CLIENT_ROOT}{self.feed_dir}/'

    @property
    def feed_url(self) -> str:
        return f'https://{RELEASES_HOST}{self.path_prefix}{FEED_FILE}'

    def package_name(self, version) -> str:
        """The package's one top folder, also the stem of the ZIP and of its sidecar."""
        return f'NucleusClient-{version}-{self.package_suffix}'

    @property
    def required_files(self) -> tuple:
        """What every client package must list."""
        return (self.source_exe, self.game_library)

    @property
    def required_executables(self) -> tuple:
        """The files a package must mark executable (none where file modes do not exist)."""
        return (self.source_exe,) if self.posix else ()


WINDOWS = ClientPlatform(key='windows-x86_64', label='Windows', feed_dir='windows', package_suffix='win64',
                         source_exe='melee_source.exe', game_library='melee_game.dll',
                         posix=False, fighter_plugins=True,
                         sidecar_names_platform=False)
LINUX = ClientPlatform(key='linux-x86_64', label='Linux', feed_dir='linux', package_suffix='linux-x86_64',
                       source_exe='melee_source', game_library='melee_game.so',
                       posix=True, fighter_plugins=False, sidecar_names_platform=True)
MAC = ClientPlatform(key='mac-arm64', label='macOS', feed_dir='mac', package_suffix='mac-arm64',
                     source_exe='Nucleus.app/Contents/MacOS/melee_source',
                     game_library='Nucleus.app/Contents/Resources/melee_game.so',
                     posix=True, fighter_plugins=False, sidecar_names_platform=True,
                     resources='Nucleus.app/Contents/Resources')

ALL = (WINDOWS, LINUX, MAC)
UNSUPPORTED_MESSAGE = 'Nucleus Unlocked runs on Windows, Linux, and Apple silicon Macs with macOS 15 or later.'
DEFAULT_GLIBC = (2, 38)


def glibc_version(value):
    """Parse the release's major.minor requirement or the version reported by GNU libc."""
    match = re.fullmatch(r'([0-9]{1,4})\.([0-9]{1,4})', value) if isinstance(value, str) else None
    return tuple(map(int, match.groups())) if match else None


def host_glibc():
    """Ask the running Linux system which GNU libc it loaded. None on another libc."""
    try:
        name, _, version = os.confstr('CS_GNU_LIBC_VERSION').partition(' ')
    except (AttributeError, OSError, ValueError):
        return None
    return glibc_version(version) if name == 'glibc' else None


def linux_arch_error():
    machine = system_platform.machine()
    if machine.lower() not in ('x86_64', 'amd64'):
        return f'Nucleus Unlocked needs 64-bit x86 Linux (x86-64). This PC reports {machine or "an unknown architecture"}.'
    return None


def linux_glibc_error(minimum):
    have = host_glibc()
    if have is not None and have >= minimum:
        return None
    needed = '.'.join(map(str, minimum))
    have_text = 'This PC has glibc ' + '.'.join(map(str, have)) if have else 'This PC did not report a glibc version'
    # Ubuntu 24.04 has glibc 2.39. For newer floors, avoid naming an Ubuntu release we haven't verified.
    requirement = f'Linux with glibc {needed} or newer'
    if minimum <= (2, 39):
        requirement = f'Ubuntu 24.04 or newer, or another Linux with glibc {needed} or newer'
    return f'Nucleus Unlocked needs {requirement}. {have_text}.'


def for_system(system, *, machine=None, mac_version=None) -> ClientPlatform | None:
    """The client for this system. On Darwin, require native arm64 and macOS 15 or later."""
    if system == 'win32':
        return WINDOWS
    if isinstance(system, str) and system.startswith('linux'):
        return LINUX
    if system == 'darwin' and mac_play_error(machine=machine, mac_version=mac_version) is None:
        return MAC
    return None


def by_key(key) -> ClientPlatform | None:
    """The platform a feed key or a publisher's --platform names ('windows-x86_64', 'windows', 'linux'...)."""
    for platform in ALL:
        if key in (platform.key, platform.feed_dir, platform.label.lower()):
            return platform
    return None


def current() -> ClientPlatform | None:
    """This computer's client platform, or None where Nucleus Unlocked does not run."""
    return for_system(sys.platform)


def host() -> ClientPlatform:
    """``current()``, or default names for status readers on an unsupported host."""
    return current() or WINDOWS
