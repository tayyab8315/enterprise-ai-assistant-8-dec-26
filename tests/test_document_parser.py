import pytest

from enterprise_assistant.document_parser import DocumentFailure, Section, chunk_sections, parse_document


def test_csv_and_text_locations():
    rows = parse_document("fixture.csv", b'name,value\n"test, item",42\n')
    assert rows[1].location == "CSV record 2"
    assert "test, item" in rows[1].text
    text = parse_document("fixture.txt", b"First\n\nThird")
    assert [s.location for s in text] == ["line 1", "line 3"]


def test_chunk_overlap_preserves_source():
    source = "word " * 400
    chunks = chunk_sections((Section("page 7", source),), size=200, overlap=40)
    assert len(chunks) > 1
    assert all(c.location == "page 7" and c.text in source and len(c.text) <= 200 for c in chunks)
    assert chunks[0].text[-40:] == chunks[1].text[:40]


@pytest.mark.parametrize("name,data", [("file.exe", b"test"), ("file.txt", b"\xff"), ("file.txt", b"")])
def test_unsupported_and_invalid_input(name, data):
    with pytest.raises(DocumentFailure):
        parse_document(name, data)
