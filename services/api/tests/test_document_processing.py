from app.services.document_processing import CHUNK_OVERLAP_CHARS, MAX_CHUNK_CHARS, chunk_text


def test_chunking_is_bounded_ordered_and_overlapping():
    text = ' '.join(f'word-{index}' for index in range(600))
    chunks = chunk_text(text, page_number=3)
    assert len(chunks) > 1
    assert all(0 < len(chunk.content) <= MAX_CHUNK_CHARS for chunk in chunks)
    assert all(chunk.page_number == 3 for chunk in chunks)
    assert all(chunk.start_offset < chunk.end_offset for chunk in chunks)
    assert all(current.start_offset < previous.end_offset for previous, current in zip(chunks, chunks[1:]))
    assert all(previous.end_offset - current.start_offset <= CHUNK_OVERLAP_CHARS for previous, current in zip(chunks, chunks[1:]))


def test_chunking_normalizes_whitespace_and_ignores_empty_text():
    assert chunk_text(' \n\t ') == []
    chunks = chunk_text('  first   line\n\n second\tline  ')
    assert [chunk.content for chunk in chunks] == ['first line\nsecond line']
