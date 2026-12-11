import struct
import wave

import pytest
from pcm_wave import read_pcm


@pytest.mark.parametrize('extensible', [False, True])
def test_pcm_evidence_preserves_samples(tmp_path, extensible):
    samples = struct.pack('<hhhh', -2000, 17000, -30000, 15)
    fmt = struct.pack('<HHIIHH', 65534 if extensible else 1, 1, 16000, 32000, 2, 16)
    if extensible:
        fmt += struct.pack('<HHI', 22, 16, 4) + bytes.fromhex('0100000000001000800000aa00389b71')
    chunks = b'fmt ' + struct.pack('<I', len(fmt)) + fmt + b'data' + struct.pack('<I', len(samples)) + samples
    original = b'RIFF' + struct.pack('<I', len(chunks) + 4) + b'WAVE' + chunks
    path = tmp_path / 'decoded.wav'
    path.write_bytes(original)
    with read_pcm(path) as pcm:
        assert pcm.getparams()[:4] == (1, 2, 16000, 4)
        assert pcm.readframes(4) == samples
    assert path.read_bytes() == original


def test_extensible_non_pcm_is_not_mistaken_for_samples(tmp_path):
    fmt = struct.pack('<HHIIHHHHI', 65534, 1, 16000, 32000, 2, 16, 22, 16, 4)
    fmt += bytes.fromhex('0300000000001000800000aa00389b71')  # IEEE float, not PCM
    chunks = b'fmt ' + struct.pack('<I', len(fmt)) + fmt + b'data' + struct.pack('<I', 4) + b'\0' * 4
    path = tmp_path / 'not-pcm.wav'
    path.write_bytes(b'RIFF' + struct.pack('<I', len(chunks) + 4) + b'WAVE' + chunks)
    with pytest.raises(wave.Error):
        read_pcm(path)
