"""Generate reproducible synthetic identities; scores are test scenarios, not bureau thresholds."""
import csv
import json
from pathlib import Path
import random

ROOT = Path(__file__).resolve().parent
rng = random.Random(20261127)
profiles = [('A', 'Bagus', 850, 1, 0), ('B', 'Cukup bagus', 760, 1, 0),
            ('C', 'Sedang', 650, 2, 15), ('D', 'Buruk', 540, 3, 90),
            ('E', 'Sangat buruk', 300, 5, 180)]
rows = []
for kind in ['PERSONAL', 'CORPORATE']:
    for letter, description, score, collectibility, overdue in profiles:
        for suffix in range(1, 4):
            index = len(rows) + 1
            rows.append({'type': kind, 'id_type': 'KTP' if kind == 'PERSONAL' else 'NPWP',
                         'id_no': f'990099{index:010d}',
                         'name': ('Dummy ' if kind == 'PERSONAL' else 'PT Dummy ') + rng.choice(['Aruna', 'Baskara', 'Cakrawala', 'Damar', 'Elang']) + f' {index:02d}',
                         'date_of_birth': f'{rng.randint(1975, 1998)}-{rng.randint(1,12):02d}-{rng.randint(1,28):02d}' if kind == 'PERSONAL' else '',
                         'id_pefindo': f'9900{index:011d}', 'rating': f'{letter}{suffix}',
                         'risk_grade': f'RR{letter}{suffix}', 'score': score - (suffix - 1) * 10,
                         'scenario': description, 'collectibility': collectibility, 'days_past_due': overdue,
                         'pod': round({'A': 0.2, 'B': 1.0, 'C': 6.0, 'D': 15.0, 'E': 60.0}[letter] + suffix / 10, 2),
                         'plafond': rng.randint(10, 100) * 1000000})
(ROOT / 'test-identities.json').write_text(json.dumps(rows, indent=2) + '\n')
with (ROOT / 'test-identities.csv').open('w', newline='') as f:
    writer = csv.DictWriter(f, fieldnames=list(rows[0]))
    writer.writeheader()
    writer.writerows(rows)
