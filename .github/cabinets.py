"""Canonical BELLEZE vocabulary shared with the dashboard. No inferred brand hits."""
import json
import re
from pathlib import Path

CATALOG = json.loads(Path(__file__).with_name('belleze.json').read_text(encoding='utf-8'))


def normalize(text):
    words = re.sub(r'[^a-z0-9]+', ' ', text.lower())
    words = re.sub(r'\b(center|centre|sideboard|cabinet|unit|stand|console|bookcase|system|piece|credenza|fireplace|door|buffet|wall)s\b', r'\1', words)
    return ' ' + words.strip() + ' '


def contains(text, phrases):
    return any(normalize(phrase) in text for phrase in phrases)


GROUPS = {term: section[:2] for section, terms in CATALOG['categories'].items() for term in terms}
ALIASES = {term: [term, *CATALOG['aliases'].get(term, [])] for term in GROUPS}


def cabinet_tags(text, confirmed=True):
    words = normalize(text)
    hits = {term for term, variants in ALIASES.items() if contains(words, variants)}
    if ' ikea besta ' in words or ' ikea bestå ' in text.lower():
        hits.add('Cabinet System')
    # Do not tag incidental appliances, buffets or pet enclosures as cabinets.
    context = contains(words, CATALOG['context']) or any(
        GROUPS[t] == 'P0' and t not in CATALOG['guarded'] and t != 'Sideboard' for t in hits)
    if contains(words, CATALOG['exclude']):
        if not contains(words, ['sideboard','credenza','buffet cabinet']):
            hits.discard('Sideboard')
        hits.difference_update(['Hutch','Wall Unit'])
    if not context and not contains(words, ['sideboard','credenza','dining room','buffet table']):
        hits.discard('Sideboard')
    if not context and 'Sideboard' not in hits:
        if not contains(words,['built ins','builtins']):
            hits.discard('Built-ins')
        if not contains(words,['entertainment wall unit','wall unit for tv','tv wall unit']):
            hits.discard('Wall Unit')
        if not contains(words,['china hutch','dining hutch','kitchen hutch']):
            hits.discard('Hutch')
    if 'Mid-Century Modern' in hits or 'Organic Modern' in hits:
        hits.discard('Modern')
    furniture = context or any(GROUPS[t] == 'P0' for t in hits)
    tags = []
    if not confirmed:
        tags.extend(code for code in CATALOG['productCodes'] if normalize(code) in words)
    if confirmed and ' belleze furniture ' in words:
        tags.append('belleze furniture')
    if confirmed and 'belleze.com' in text.lower():
        tags.append('belleze.com')
    if confirmed or furniture:
        tags.extend(term for term in CATALOG['series'] if normalize(term) in words)
    for term, domain in CATALOG['competitors'].items():
        if contains(words,[term,domain]):
            tags.append(term)
    if furniture:
        tags.extend(term for term in GROUPS if term in hits)
    return tags


def cabinet_opportunity(tags):
    return any(t in GROUPS for t in tags)


def choice_signal(text):
    return contains(normalize(text), CATALOG['intent'])
