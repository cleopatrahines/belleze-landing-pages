"""Attach only known product labels to confirmed BELLEZE alerts."""
import json
import re
from pathlib import Path

CATALOG = json.loads(Path(__file__).with_name('belleze.json').read_text(encoding='utf-8'))


def normalize(text):
    words = re.sub(r'[^a-z0-9]+', ' ', text.lower())
    words = re.sub(r'\b(center|sideboard|cabinet|unit|stand|console|bookcase|system|piece)s\b', r'\1', words)
    return ' ' + words.strip() + ' '


def cabinet_tags(text, confirmed=True):
    words = normalize(text)
    tags = []
    if 'belleze.com' in text.lower():
        tags.append('belleze.com')
    if confirmed:
        for label in [*CATALOG['series'], *CATALOG['brandTerms']]:
            value = label.removeprefix('BELLEZE ') if label in CATALOG['series'] else label
            variants = [value, *CATALOG['aliases'].get(label, [])]
            if any(normalize(alias) in words for alias in variants):
                tags.append(label)
    for label, domain in CATALOG['competitors'].items():
        if normalize(label) in words or normalize(domain) in words:
            tags.append(label)
    for section in CATALOG['categories'].values():
        for term in section:
            if any(normalize(alias) in words for alias in [term, *CATALOG['aliases'].get(term, [])]):
                tags.append(term)
    return tags
