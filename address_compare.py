"""Score how similar two street addresses are.

Usage:
    python address_compare.py "<first address>" "<second address>"
    python address_compare.py            # run the built-in examples

Requires Python 3.9+ and pandas. Reads no files and makes no network calls.
"""

import re
import sys
import unicodedata
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Optional

import pandas as pd

ABBREVIATIONS = {
    'st': 'street', 'str': 'street', 'ave': 'avenue', 'av': 'avenue',
    'rd': 'road', 'dr': 'drive', 'blvd': 'boulevard', 'ln': 'lane',
    'ct': 'court', 'pl': 'place', 'hwy': 'highway', 'pkwy': 'parkway', 'ter': 'terrace',
    'n': 'north', 's': 'south', 'e': 'east', 'w': 'west',
    'ne': 'northeast', 'nw': 'northwest', 'se': 'southeast', 'sw': 'southwest',
    '#': 'unit', 'apt': 'unit', 'ste': 'unit', 'suite': 'unit', 'unit': 'unit',
}
STREET_TYPES = {'street', 'avenue', 'road', 'drive', 'boulevard', 'lane', 'court',
                'place', 'highway', 'parkway', 'terrace'}
DIRECTIONS = {'north', 'south', 'east', 'west',
              'northeast', 'northwest', 'southeast', 'southwest'}
WEIGHTS = {'number': 0.25, 'street': 0.35, 'unit': 0.05, 'city': 0.15, 'region': 0.10, 'postal': 0.10}
MISMATCHED_NUMBER_CAP = 0.6  # a different house number usually means a different address

EXAMPLES = [
    ('123 N Main St, Springfield, IL 62701', '123 North Main Street, Springfield, IL 62701'),
    ('123 N Main St Apt 4, Springfield, IL 62701', '123 North Main Street, Unit 4, Springfield IL 62701'),
    ('1600 Pennsylvania Ave NW, Washington, DC 20500', '1600 Pennsylvania Avenue Northwest, Washington, DC 20500'),
    ('123 Main St, Springfield, IL 62701', '125 Main St, Springfield, IL 62701'),
    ('123 Main St, Springfield, IL 62701', '123 Main Street, Springfield, IL 62702'),
    ('10 Main St, St. Louis, MO 63101', '10 Main Street, Saint Louis, MO 63101'),
    ('42 Elm Road, Austin, TX 73301', '99 Oak Lane, Boston, MA 02110'),
]


def canon(token: str) -> str:
    return ABBREVIATIONS.get(token, token)


def normalize(text: str) -> str:
    """Lower-case, drop accents and punctuation (keeping '#'), and collapse spaces."""
    text = unicodedata.normalize('NFKD', text)
    text = ''.join(ch for ch in text if not unicodedata.combining(ch)).lower()
    text = re.sub(r'[^a-z0-9# ]+', ' ', text.replace('#', ' # '))
    return ' '.join(text.split())


def split_street_and_tail(tokens: list[str]) -> tuple[list[str], list[str]]:
    """Without commas, the street ends at its first street-type word, plus a directional after it."""
    ends = [i for i, token in enumerate(tokens) if i > 0 and canon(token) in STREET_TYPES]
    if not ends:
        return tokens, []
    end = ends[0] + 1
    if end < len(tokens) and canon(tokens[end]) in DIRECTIONS:
        end += 1
    return tokens[:end], tokens[end:]


def pop_unit(tokens: list[str]) -> tuple[str, list[str]]:
    for i, token in enumerate(tokens[:-1]):
        if canon(token) == 'unit':
            return tokens[i + 1], tokens[:i] + tokens[i + 2:]
    return '', tokens


@dataclass
class Address:
    number: str = ''
    street: str = ''
    unit: str = ''
    city: str = ''
    region: str = ''
    postal: str = ''


def parse_address(raw: str) -> Address:
    segments = [segment for segment in raw.split(',') if segment.strip()]
    if len(segments) > 1:
        street_tokens = normalize(segments[0]).split()
        tail_tokens = normalize(' '.join(segments[1:])).split()
    else:
        street_tokens, tail_tokens = split_street_and_tail(normalize(raw).split())

    unit, street_tokens = pop_unit(street_tokens)
    if not unit:
        unit, tail_tokens = pop_unit(tail_tokens)

    tail = ' '.join(tail_tokens)
    postal = ''
    match = re.search(r'\b(\d{5})(?: \d{4})?\b', tail)
    if match:
        postal = match.group(1)
        tail = f'{tail[:match.start()]} {tail[match.end():]}'
    tail_tokens = tail.split()
    region = ''
    if tail_tokens and len(tail_tokens[-1]) == 2 and tail_tokens[-1].isalpha():
        region = tail_tokens.pop()

    street = [canon(token) for token in street_tokens]
    number = ''
    if street and re.fullmatch(r'\d+[a-z]?', street[0]):
        number, street = street[0], street[1:]

    return Address(number=number, street=' '.join(street), unit=unit,
                   city=' '.join(tail_tokens), region=region, postal=postal)


def field_similarity(name: str, left: str, right: str) -> Optional[float]:
    if not left or not right:
        return None
    if name in ('street', 'city'):
        return SequenceMatcher(None, left, right).ratio()
    return 1.0 if left == right else 0.0


def verdict_for(score: float) -> str:
    if score >= 0.9:
        return 'Same address'
    if score >= 0.75:
        return 'Probably the same address'
    if score >= 0.5:
        return 'Similar: check manually'
    return 'Different addresses'


@dataclass
class Comparison:
    score: float
    verdict: str
    fields: pd.DataFrame


def compare_addresses(first: str, second: str) -> Comparison:
    left, right = parse_address(first), parse_address(second)
    rows, earned, possible = [], 0.0, 0.0
    for name, weight in WEIGHTS.items():
        a, b = getattr(left, name), getattr(right, name)
        similarity = field_similarity(name, a, b)
        if similarity is not None:
            earned += weight * similarity
            possible += weight
        rows.append({
            'field': name,
            'address 1': a or '-',
            'address 2': b or '-',
            'similarity': 'not compared' if similarity is None else round(similarity, 2),
        })
    score = earned / possible if possible else 0.0
    if left.number and right.number and left.number != right.number:
        score = min(score, MISMATCHED_NUMBER_CAP)
    return Comparison(score=score, verdict=verdict_for(score), fields=pd.DataFrame(rows))


def show(first: str, second: str) -> pd.DataFrame:
    result = compare_addresses(first, second)
    print(f'{result.score:.0%} similar: {result.verdict}')
    return result.fields


def main(argv: list[str]) -> int:
    if len(argv) == 2:
        print(show(argv[0], argv[1]).to_string(index=False))
        return 0
    if argv:
        print('Usage: python address_compare.py "<first address>" "<second address>"', file=sys.stderr)
        return 2
    for first, second in EXAMPLES:
        result = compare_addresses(first, second)
        print(f'{result.score:.0%}  {result.verdict}: {first!r} vs {second!r}')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
