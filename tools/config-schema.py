#!/usr/bin/env python3
"""Écrit docs/kassette-config.schema.json depuis le modèle pydantic (kassette/model.py)."""
import json
import os
import sys

RACINE = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, RACINE)
from kassette.model import json_schema  # noqa: E402

with open(os.path.join(RACINE, 'docs', 'kassette-config.schema.json'), 'w') as f:
    json.dump(json_schema(), f, indent=1, ensure_ascii=False)
    f.write('\n')
print('docs/kassette-config.schema.json')
