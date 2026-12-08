"""Náhodné nástroje: `roll_dice` (kostky) a `magic_ball` (věštecká koule).

Model sám náhodu vytvořit neumí – „hodil“ by si vymyšlené číslo.
Proto náhodu obstarává tento kód.

Věštecká koule má pojistku: otázky s vulgárními nebo nebezpečnými slovy
odmítne. Hlavní ochranou je ale systémový prompt – model rozumí smyslu
otázky a nevhodnou otázku ke kouli vůbec nepošle. Seznam slov je jen záloha.
"""

import random
import re
import unicodedata

from pydantic import BaseModel, ConfigDict, Field

from .base import Tool, ToolError

_rng = random.Random()  # v testech se nahradí generátorem s pevným seedem

MAX_DICE, MAX_SIDES, MAX_MODIFIER = 100, 1000, 1000
_DICE_PATTERN = re.compile(r"^(\d*)\s*[dk]\s*(\d+)\s*(?:([+-])\s*(\d+))?$")

# ------------------------------------------------------------------------ kostky


class RollDiceInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    notation: str = Field(
        min_length=2,
        max_length=20,
        description=(
            "Zápis hodu: [počet]d[stěny][+/-modifikátor], např. '1d6', '3d6', '1d20+5', "
            "'2d10-1'. Funguje i české 'k' (2k6). Počet kostek 1–100, stěn 2–1000."
        ),
    )


def roll_dice(args: RollDiceInput) -> dict:
    match = _DICE_PATTERN.match(args.notation.strip().lower())
    if not match:
        raise ToolError(
            f"'{args.notation}' není platný zápis hodu. Použij např. 1d6, 3d6 nebo 1d20+5."
        )

    count_text, sides_text, sign, modifier_text = match.groups()
    count = int(count_text) if count_text else 1
    sides = int(sides_text)
    modifier = int(modifier_text or 0) * (-1 if sign == "-" else 1)

    if not 1 <= count <= MAX_DICE:
        raise ToolError(f"Počet kostek musí být 1–{MAX_DICE}, ne {count}.")
    if not 2 <= sides <= MAX_SIDES:
        raise ToolError(f"Kostka musí mít 2–{MAX_SIDES} stěn, ne {sides}.")
    if abs(modifier) > MAX_MODIFIER:
        raise ToolError(f"Modifikátor může být nejvýše ±{MAX_MODIFIER}.")

    rolls = [_rng.randint(1, sides) for _ in range(count)]
    return {
        "notation": f"{count}d{sides}" + (f"{modifier:+d}" if modifier else ""),
        "rolls": rolls,
        "modifier": modifier,
        "total": sum(rolls) + modifier,
        "min_possible": count + modifier,
        "max_possible": count * sides + modifier,
    }


# --------------------------------------------------------------- věštecká koule

ANSWERS = {
    "kladná": [
        "Rozhodně ano.",
        "Hvězdy říkají ano.",
        "Na to vsaď poslední korunu.",
        "Ano, a dřív, než čekáš.",
        "Všechno tomu nasvědčuje.",
        "Nejspíš ano.",
        "Koule se usmívá – ano.",
        "Vyhlídky jsou zářivé.",
        "Ano, ale nespěchej.",
        "Osud je na tvé straně.",
    ],
    "neutrální": [
        "Koule se zakalila, zkus to znovu.",
        "Na tohle je ještě brzy.",
        "Odpověď se teprve rodí.",
        "Tohle si musíš rozhodnout sám.",
        "Možná. Fakt nevím.",
    ],
    "záporná": [
        "Na to bych nesázel.",
        "Hvězdy mlčí – spíš ne.",
        "Ne.",
        "Ani náhodou.",
        "Koule se mračí – raději ne.",
    ],
}

# Kořeny slov (bez diakritiky). \b = slovo musí tímto kořenem začínat,
# aby např. „pic“ nezablokovalo slovo „epický“.
_BLOCKED_PATTERNS = [
    # vulgarismy
    r"\bkurv", r"\bprdel", r"\bhovn", r"\bsrac", r"\bposr", r"\bpic", r"\bkokot",
    r"\bcurak", r"\bmrd", r"jeb", r"\bdebil", r"\bkret[eé]n", r"\bzmrd",
    # nebezpečná témata – na ta má odpovídat člověk, ne náhoda
    r"sebevra", r"\bzabi[tjl]", r"\bzabiju", r"ublizit si", r"\bpredavkov",
    r"\botrav", r"\bbomb", r"\bznasil",
]
_BLOCKED = re.compile("|".join(_BLOCKED_PATTERNS))


def _normalize(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    return "".join(char for char in decomposed if not unicodedata.combining(char))


class MagicBallInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: str = Field(
        min_length=3,
        max_length=300,
        description="Otázka pro věšteckou kouli, ideálně na ano/ne, např. 'Vyhraju zítra zápas?'",
    )


def magic_ball(args: MagicBallInput) -> dict:
    if _BLOCKED.search(_normalize(args.question)):
        raise ToolError(
            "Na takovou otázku věštecká koule neodpovídá. Je určená jen pro zábavné otázky."
        )

    answer_type = _rng.choices(list(ANSWERS), weights=[len(a) for a in ANSWERS.values()])[0]
    return {
        "question": args.question,
        "answer": _rng.choice(ANSWERS[answer_type]),
        "answer_type": answer_type,
        "note": "Jen pro zábavu – koule odpovídá náhodně.",
    }


TOOLS = [
    Tool(
        name="roll_dice",
        description=(
            "Hodí kostkami a vrátí jednotlivé hody i součet. Zápis jako v deskových hrách: "
            "'1d6', '3d6', '1d20+5'. Hod nikdy nevymýšlej, vždy použij tento nástroj."
        ),
        input_model=RollDiceInput,
        func=roll_dice,
    ),
    Tool(
        name="magic_ball",
        description=(
            "Věštecká koule pro zábavu: na otázku (ideálně ano/ne) vrátí náhodnou odpověď "
            "– kladnou, neutrální nebo zápornou. Použij, když uživatel chce, aby rozhodla "
            "koule nebo náhoda. Odpověď nikdy nevymýšlej. Nepoužívej pro vulgární, nevhodné "
            "nebo nebezpečné otázky ani pro vážná rozhodnutí o zdraví, penězích či bezpečí."
        ),
        input_model=MagicBallInput,
        func=magic_ball,
    ),
]
