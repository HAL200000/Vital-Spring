from collector.journals import build_index, journal_evidence


def test_family_membership_and_title_matching():
    assert journal_evidence('CELL HOST AND MICROBE')['family'] == 'Cell'
    assert journal_evidence('Science Advances')['family'] == 'Science'
    assert journal_evidence('Science (New York, N.y.)')['journal'] == 'Science'
    assert journal_evidence('Cell Biology International')['status'] == 'needs_verification'
    assert journal_evidence('Lancet. Oncology')['value'] == 33.7


def test_jif_is_strict_and_traceable():
    index = build_index(dict(families=[dict(family='Nature', source='publisher', journals=['甲刊','乙刊','丙刊'])], jif_year=2025, jif=[
        dict(journal='甲刊', value=10.0, source='test'),
        dict(journal='乙刊', value=10.1, source='test')]))
    assert index['甲刊']['status'] == 'below_threshold'
    assert index['乙刊']['status'] == 'eligible'
    assert index['乙刊']['year'] == 2025
    assert index['乙刊']['jif_source'] == 'test'
    assert index['乙刊']['family_source'] == 'publisher'
    assert index['丙刊']['status'] == 'needs_verification'
    assert journal_evidence('Genome Medicine')['status'] != 'eligible'
    assert journal_evidence('Scientific Reports')['status'] == 'below_threshold'
    assert journal_evidence('Nature Communications')['status'] == 'eligible'
    assert journal_evidence('Science (New York, N.Y.)')['status'] == 'eligible'
