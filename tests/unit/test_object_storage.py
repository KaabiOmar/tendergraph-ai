from uuid import uuid4

import pytest

from storage.object_storage import (
    PrivateCategory,
    build_private_key,
    key_belongs_to,
    sanitize_filename,
)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("../../etc/passwd", "passwd"),
        ("..\\..\\windows\\system32\\cmd.exe", "cmd.exe"),
        ("/absolute/path/RC.pdf", "RC.pdf"),
        ("Mémoire technique (v2).docx", "Memoire_technique_v2_.docx"),
    ],
)
def test_sanitize_filename_neutralizes_paths(raw, expected):
    assert sanitize_filename(raw) == expected


@pytest.mark.parametrize("raw", ["", "..", "/", "../.."])
def test_sanitize_filename_rejects_empty_results(raw):
    with pytest.raises(ValueError):
        sanitize_filename(raw)


def test_private_key_is_scoped_to_organization():
    org, other = uuid4(), uuid4()
    key = build_private_key(org, PrivateCategory.TENDER_DOCUMENTS, uuid4(), "../../RC.pdf")
    assert key.startswith(f"{org}/tender-documents/")
    assert key.endswith("/RC.pdf")
    assert key_belongs_to(key, org)
    assert not key_belongs_to(key, other)


def test_key_with_traversal_never_belongs():
    org = uuid4()
    assert not key_belongs_to(f"{org}/../{uuid4()}/secret.pdf", org)
