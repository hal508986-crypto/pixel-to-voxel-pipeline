import io
import zipfile

import numpy as np

from tools.character_creator.cli import _npz_arrays_equal


def _npz_bytes(values: dict[str, np.ndarray], compression: int = zipfile.ZIP_DEFLATED) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=compression) as archive:
        for name, value in values.items():
            payload = io.BytesIO()
            np.save(payload, value, allow_pickle=False)
            archive.writestr(f"{name}.npy", payload.getvalue())
    return buffer.getvalue()


def test_npz_identity_uses_arrays_and_not_archive_compression_bytes():
    values = {"coords": np.array([[1, 2, 3]], dtype=np.int16), "bone_id": np.array([4], dtype=np.uint8)}
    first = _npz_bytes(values)
    second = _npz_bytes({name: value.copy() for name, value in values.items()}, zipfile.ZIP_STORED)
    assert first != second
    assert _npz_arrays_equal(first, second)


def test_npz_identity_rejects_changed_array_or_field_set():
    first = _npz_bytes({"coords": np.array([[1, 2, 3]], dtype=np.int16)})
    changed_value = _npz_bytes({"coords": np.array([[1, 2, 4]], dtype=np.int16)})
    changed_fields = _npz_bytes({"coords": np.array([[1, 2, 3]], dtype=np.int16), "bone_id": np.array([4], dtype=np.uint8)})
    assert not _npz_arrays_equal(first, changed_value)
    assert not _npz_arrays_equal(first, changed_fields)
