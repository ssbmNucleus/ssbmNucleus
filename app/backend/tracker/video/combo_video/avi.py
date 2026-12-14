"""Read AVI frame slots while a renderer writes the dump."""


class DumpSlots:
    """The frame slots of an AVI Dolphin is still writing, read as it grows:
    every video chunk ('00dc'/'00db'), the zero-size ones ffmpeg's muxer
    writes for frames Dolphin did not present included. Slot k is dump frame
    k. Reads only what is new since the last call."""

    def __init__(self, path):
        self.path = path
        self.pos = 12          # past 'RIFF' size 'AVI '
        self.slots = 0
        self.empty = []        # slot indexes Dolphin left empty

    def read(self):
        try:
            with open(self.path, "rb") as f:
                f.seek(self.pos)
                data = f.read()
        except OSError:
            return self.slots
        at = 0
        while at + 8 <= len(data):
            cid = data[at:at + 4]
            size = int.from_bytes(data[at + 4:at + 8], "little")
            if cid in (b"RIFF", b"LIST"):       # a list: its chunks follow
                if at + 12 > len(data):
                    break
                at += 12
                continue
            step = 8 + size + (size & 1)
            if cid[2:] in (b"dc", b"db"):
                if at + step > len(data) and size:
                    break                       # a frame still being written
                if not size:
                    self.empty.append(self.slots)
                self.slots += 1
            elif at + step > len(data):
                break
            at += step
        self.pos += at
        return self.slots
