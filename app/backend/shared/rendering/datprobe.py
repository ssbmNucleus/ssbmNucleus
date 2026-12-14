"""Backend import and CLI for the reader shared with the standalone processor."""

import sys
from pathlib import Path

# The frozen spec ships processor sources as data under _MEIPASS. Source-tree
# callers such as the harness can invoke this module before core.config loads.
app_root = Path(getattr(sys, '_MEIPASS', Path(__file__).resolve().parents[3]))
processor = str(app_root / 'utility' / 'tools' / 'processor')
if processor not in sys.path:
    sys.path.insert(0, processor)

from datprobe import (  # noqa: E402
    DatFile as DatFile,
    HEADER_SIZE as HEADER_SIZE,
    Image as Image,
    TEX_FMT as TEX_FMT,
    TLUT_FMT as TLUT_FMT,
    TexAnimInfo as TexAnimInfo,
    Tlut as Tlut,
    TobjInfo as TobjInfo,
    _rgb565 as _rgb565,
    _rgb5a3 as _rgb5a3,
    decode_image as decode_image,
    gx_image_size as gx_image_size,
    main,
    probe as probe,
    samples_textures as samples_textures,
    save_png as save_png,
)


if __name__ == '__main__':
    raise SystemExit(main())
