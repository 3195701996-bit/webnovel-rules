"""Read CoreAudio's PCM WAV evidence on Python 3.11 as well as 3.12.

3.11's wave module rejects WAVE_FORMAT_EXTENSIBLE, even when the subformat
is uncompressed PCM. Normalize only that header in memory; retain every
sample and reject all other encodings using the standard wave reader.
"""
from io import BytesIO
import struct
import wave


def read_pcm(path):
    data = path.read_bytes()
    if data[:4] == b'RIFF' and data[8:12] == b'WAVE':
        offset = 12
        while offset + 8 <= len(data):
            tag, size = struct.unpack_from('<4sI', data, offset)
            start = offset + 8
            if tag == b'fmt ':
                if size >= 40 and start + size <= len(data) and data[start:start+2] == b'\xfe\xff':
                    extra, valid_bits = struct.unpack_from('<HH', data, start + 16)
                    bits = struct.unpack_from('<H', data, start + 14)[0]
                    pcm_guid = bytes.fromhex('0100000000001000800000aa00389b71')
                    if extra >= 22 and valid_bits == bits and data[start+24:start+40] == pcm_guid:
                        data = data[:start] + b'\x01\x00' + data[start+2:]
                break
            offset = start + size + (size & 1)
    return wave.open(BytesIO(data), 'rb')
