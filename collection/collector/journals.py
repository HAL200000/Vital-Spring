"""Documented journal-family membership and annual Journal Impact Factors."""
import json
import re
from pathlib import Path


def title_key(title):
    words = re.findall(r'\w+', (title or '').casefold().replace('&', ' and '))
    return ' '.join(words[1:] if words[:1] == ['the'] else words)


def build_index(catalog):
    index = {}
    for group in catalog['families']:
        for journal in group['journals']:
            index[title_key(journal)] = dict(
                status='needs_verification', basis='NCS_family', journal=journal,
                family=group['family'], source=group['source'], family_source=group['source'])
    for row in catalog['jif']:
        key = title_key(row['journal'])
        evidence = index.setdefault(key, dict(journal=row['journal'], basis='annual_JIF', source=row['source']))
        evidence.update(year=catalog['jif_year'], value=row['value'], jif_source=row['source'])
        if 'family' in evidence:
            evidence['basis'] = 'NCS_family_and_annual_JIF'
            evidence['status'] = 'eligible' if row['value'] > 10 else 'below_threshold'
        else:
            evidence['status'] = 'below_threshold' if row['value'] <= 10 else 'needs_verification'
    for alias in catalog.get('aliases', []):
        index[title_key(alias['title'])] = index[title_key(alias['journal'])]
    return index


CATALOG = json.loads((Path(__file__).resolve().parents[1] / 'journal_evidence.json').read_text('utf-8'))
INDEX = build_index(CATALOG)


def journal_evidence(title):
    return INDEX.get(title_key(title), dict(status='needs_verification', journal=title))
