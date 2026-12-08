"""Společný základ všech nástrojů.

Každý nástroj má:
- jméno a popis (podle nich se model rozhoduje, zda nástroj použít),
- Pydantic model vstupu (z něj vznikne JSON schéma pro API a zároveň slouží k validaci),
- funkci, která dostane už zvalidovaný vstup a vrátí výsledek jako dict.
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel


class ToolError(Exception):
    """Očekávaná chyba nástroje (např. dělení nulou, neznámá měna).

    Zpráva se pošle zpět modelu, aby na chybu mohl reagovat.
    """


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    input_model: type[BaseModel]
    func: Callable[[Any], dict]

    def schema(self) -> dict:
        """Definice nástroje ve tvaru, který očekává Anthropic API."""
        input_schema = self.input_model.model_json_schema()
        input_schema.pop("title", None)
        return {
            "name": self.name,
            "description": self.description,
            "input_schema": input_schema,
        }

    def run(self, raw_input: dict) -> dict:
        """Zvaliduje argumenty od LLM a spustí nástroj.

        Vyhazuje pydantic.ValidationError (neplatné argumenty) nebo ToolError (chyba nástroje).
        """
        args = self.input_model.model_validate(raw_input)
        return self.func(args)
