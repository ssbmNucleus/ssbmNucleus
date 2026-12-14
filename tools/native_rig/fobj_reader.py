"""Watch Lite import path for the fighter-port FigaTree/FOBJ reader."""

from tools.fighterport.fighter_port.compat.fobj_reader import (
    CHANNEL_TYPE as CHANNEL_TYPE,
    ENDIAN as ENDIAN,
    FORMAT_CODE as FORMAT_CODE,
    FORMAT_NAME as FORMAT_NAME,
    FORMAT_WIDTH as FORMAT_WIDTH,
    OPCODE_NAME as OPCODE_NAME,
    TYPE_CHANNEL as TYPE_CHANNEL,
    Track as Track,
    decode as decode,
    native_value as native_value,
    read_figatree as read_figatree,
    read_number as read_number,
    read_varint as read_varint,
)
