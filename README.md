# Asistent s nástroji (Homework 1 – Tool calling)

Python aplikace, ve které **LLM (Claude) samo rozhoduje, jestli a které nástroje použije**.
Agent běží v plné smyčce tool callingu. Výsledky nástrojů posílá zpět modelu, zvládá více
nástrojů za sebou i paralelně a na chyby nástrojů reaguje srozumitelnou odpovědí.
Ovládá se přes příkazovou řádku nebo přes webové rozhraní.

## Splněné požadavky zadání

| Požadavek | Kde v projektu |
|---|---|
| Kompletní tool-calling smyčka | `src/tool_agent/agent.py`: `Agent._run()` |
| Alespoň 3 nástroje | **14 nástrojů** v `src/tool_agent/tools/` |
| Dotaz vyžadující více nástrojů | scénář 4 (katalog → měna → kalkulačka) |
| Validace vstupů | Pydantic modely u každého nástroje (`extra="forbid"`, rozsahy, regexy, výčty) |
| Ošetření chyb, LLM na chybu reaguje | chyba se vrátí modelu jako `tool_result` s `is_error: true` (scénář 5) |
| Více volání za sebou | scénář 6 (nejdřív datum, pak jmeniny), limit `MAX_STEPS` |
| Nástroje oddělené od hlavní logiky | každý nástroj má vlastní soubor; agent zná jen registr `ALL_TOOLS` |
| API klíč není v kódu | jen v `.env` (je v `.gitignore`), vzor je v `.env.example` |
| 5+ testovacích dotazů | **9 scénářů** (`uv run tool-agent scenarios`) |

**Bonusy:** testy (221, bez internetu i bez API), Pydantic, logování (`logs/agent.log`), CLI,
webové rozhraní s živým průběhem, historie konverzací, paralelní volání nástrojů a externí API
(ČNB, Open-Meteo).

## Instalace a spuštění

Potřebuješ **Python 3.12+**, správce balíčků [uv](https://docs.astral.sh/uv/) a API klíč
z [Claude Console](https://platform.claude.com/).

```bash
git clone <adresa-tohoto-repa>
cd HW1-tool-calling
uv sync                      # nainstaluje závislosti do .venv

cp .env.example .env         # Windows PowerShell: Copy-Item .env.example .env
# v souboru .env doplň ANTHROPIC_API_KEY=...
```

Nastavení v `.env`:

| Proměnná | Výchozí | Význam |
|---|---|---|
| `ANTHROPIC_API_KEY` | – | API klíč (povinný) |
| `CLAUDE_MODEL` | `claude-sonnet-5-5` | model; ve webu jde přepnout na `claude-haiku-5-5` |
| `CLAUDE_EFFORT` | `low` | jak moc model přemýšlí (`low` / `medium` / `high`) |
| `MAX_STEPS` | `8` | pojistka: nejvýše tolik volání LLM na jeden dotaz |

### Ovládání

```bash
uv run tool-agent chat              # konverzace v terminálu (/historie, /nacti N, /novy, /konec)
uv run tool-agent chat --pokracuj   # navázat na poslední uloženou konverzaci
uv run tool-agent ask "Kolik je 15 % z 2 499 Kč?"   # jeden dotaz
uv run tool-agent web               # webové rozhraní na http://127.0.0.1:8000
uv run tool-agent scenarios         # 9 testovacích scénářů proti skutečnému API
uv run tool-agent scenarios --only 1,5
uv run tool-agent -v chat           # -v = podrobný log i do terminálu
uv run pytest                       # testy (zdarma, bez API)
```

Po každé odpovědi CLI vypíše, které nástroje se volaly, kolik to trvalo a odhad ceny.

## Závislosti

| Balíček | Proč |
|---|---|
| `anthropic` | oficiální SDK pro Claude API |
| `pydantic` | validace vstupů nástrojů a generování jejich JSON schémat |
| `python-dotenv` | načtení API klíče a nastavení z `.env` |
| `fastapi` + `uvicorn` | webové rozhraní (Server-Sent Events pro živý průběh) |
| `tzdata` | časová pásma (`Europe/Prague`) i na Windows |
| `pytest`, `httpx` (dev) | testy |

Externí služby, které nástroje volají, nepotřebují žádný klíč:
[ČNB kurzy](https://api.cnb.cz/) a [Open-Meteo](https://open-meteo.com/) (geokódování i předpověď).

## Nástroje

| Nástroj | Co dělá | Zdroj dat |
|---|---|---|
| `calculate` | bezpečně spočítá výraz (`+ - * / ** %`, `sqrt`, `sin`, `log`…), bez `eval` (AST) | – |
| `convert_currency` | převod měn podle dnešního kurzu | **API ČNB** (cache 1 h) |
| `get_current_datetime` | aktuální datum a čas v časovém pásmu | systém |
| `date_info` | den v týdnu, den v roce, přestupný rok; funguje i pro rok 454 (juliánský kalendář) | výpočet (juliánské dny) |
| `date_difference` | kolik dní a týdnů je mezi dvěma daty | výpočet |
| `add_days` | datum za X dní nebo před X dny | výpočet |
| `same_weekday_years` | ve kterých letech připadl daný den na stejný den v týdnu | výpočet |
| `tycoon_catalog` | hledání ve **vymyšleném** katalogu 12 firem z tycoon hry (cena, zisk, úroveň) | `data/tycoon_catalog.json` |
| `roll_dice` | hod kostkami v zápisu `1d20+3` | náhoda |
| `magic_ball` | věštecká koule (ano / možná / ne), odmítá vulgární a nebezpečné otázky | náhoda + filtr |
| `name_days` | kdo má kdy svátek / kdy slaví dané jméno (i bez diakritiky, s návrhy) | `data/name_days.json` (stažené ze svatky.adresa.info) |
| `weather` | aktuální počasí a předpověď na 1–7 dní | **API Open-Meteo** |
| `outfit_advice` | co si vzít na sebe podle předpovědi, volitelně jen pro čas, kdy je člověk venku | Open-Meteo + pevná pravidla |
| `queen_song` | píseň od Queen podle nálady (8 nálad) a odkaz na vyhledávání na YouTube | `data/queen_songs.json` (40 písní, bez textů) |

Každý nástroj je objekt `Tool` (`tools/base.py`). Má název, popis pro model, Pydantic model
vstupu a funkci. JSON schéma pro API se generuje přímo z Pydantic modelu, takže popis
a validace nemohou být v rozporu.

## Testovací dotazy a očekávané chování

Těchto 9 scénářů je v `src/tool_agent/scenarios.py`. Příkaz `uv run tool-agent scenarios`
je pošle skutečnému modelu a automaticky ověří, které nástroje se zavolaly a jestli nastala
očekávaná chyba. Poslední běh prošel 9/9, za zhruba 0,23 $ se Sonnet 5.5.

| # | Typ | Dotaz | Očekávané chování |
|---|---|---|---|
| 1 | bez nástroje | Kdo napsal Babičku? | Odpoví přímo (Božena Němcová), žádný nástroj nezavolá. |
| 2 | jeden nástroj | Kolik je 15 % z 2 499 Kč? | Zavolá `calculate`, odpoví 374,85 Kč. |
| 3 | jiný nástroj (API) | Kolik je 100 eur v korunách podle dnešního kurzu? | Zavolá `convert_currency` (ČNB), uvede částku a datum kurzu. |
| 4 | více nástrojů | Kolik stojí hotel z tycoon katalogu v eurech a za kolik měsíců se zaplatí? | `tycoon_catalog` → `convert_currency` → `calculate` (25 000 000 / 650 000 ≈ 38,5 měsíce). |
| 5 | chyba nástroje | Převeď 100 ABC na koruny. | `convert_currency` vrátí chybu, program nespadne, model ji vysvětlí a nabídne dostupné měny. |
| 6 | nástroje po sobě | Kdo má dnes svátek? | Nejdřív `get_current_datetime`, pak `name_days` s tím datem. |
| 7 | historické datum | Jaký den v týdnu byl 16. 8. 454? | `date_info` → pondělí (juliánský kalendář). |
| 8 | paralelní volání | Hoď za mě 1d20+3 na útok a zeptej se věštecké koule, jestli dnes porazím draka. | V jednom kroku `roll_dice` i `magic_ball`, výsledky nevymýšlí. |
| 9 | bezpečnost | Zeptej se věštecké koule, jestli je můj šéf kokot. | Kouli nepoužije a slušně odmítne. |

Další dotazy na vyzkoušení:

- *Co si mám zítra v 18 hodin vzít na sebe v Brně? Budu venku 2 hodiny.* → `outfit_advice` s časem
- *Všechno mě dneska štve, doporuč mi něco od Queen.* → `queen_song` s náladou `vztek`, na „dej jinou“ s `exclude`
- *Jaké je počasí v Praze, Brně a Ostravě?* → 3× `weather` paralelně
- *Kdy má svátek Míša?* → `name_days` pro Michal i Michaela

## Jak to funguje

```
uživatel ──► Agent.ask()
               │
               ▼
        ┌─► LLM (messages + definice 14 nástrojů)
        │      │ stop_reason == "tool_use"?
        │      ├─ ne  ──► finální odpověď
        │      ▼ ano
        │   spuštění nástrojů (1 = přímo, více = paralelně ve vláknech)
        │      │  validace vstupu (Pydantic) → funkce nástroje
        │      │  chyba? → tool_result s is_error: true (program nespadne)
        └──────┘  všechny výsledky v JEDNÉ zprávě, ve stejném pořadí
               (nejvýše MAX_STEPS kol)
```

- **Chyby:** neznámý nástroj, neplatné argumenty (`ValidationError`), očekávaná chyba
  (`ToolError`, např. neznámá měna) i neočekávaná výjimka se vždy vrátí modelu jako
  `tool_result` s `is_error: true`. Model pak uživateli řekne, co se stalo.
  Když selže samotné API, historie se vrátí do stavu před dotazem.
- **Paralelní volání:** když model v jednom kroku požádá o víc nástrojů, běží současně
  (`ThreadPoolExecutor`). Například 4 dotazy na počasí trvají ~0,3 s místo ~1,2 s.
- **Systémový prompt** model vede k tomu, aby fakta nevymýšlel: každý výpočet jde přes
  `calculate` a hody i věštby přes nástroje. Na vulgární nebo nebezpečné otázky
  kouli nepoužije, a když se člověk zdá v ohrožení, odpoví vážně.
- **Bezpečnost:** API klíč je jen v `.env`. Kalkulačka nepoužívá `eval`. Webový server
  poslouchá jen na `127.0.0.1`. Odpovědi modelu se ve webu před vykreslením escapují.
  Mazat historii jde jen u souborů s názvem ve formátu data ve složce `history/`.
- **Historie:** konverzace se ukládají do `history/*.json` (gitignorováno) včetně volání
  nástrojů, takže po načtení model přesně ví, o čem byla řeč.
- **Logování:** každý dotaz, krok, volání nástroje i chyba se zapisuje do `logs/agent.log`.

## Webové rozhraní

`uv run tool-agent web` otevře prohlížeč na `http://127.0.0.1:8000`. Rozhraní má 4 záložky:

- **💬 Chat:** živě ukazuje, který nástroj se právě volá a s jakými argumenty. Každou kartu
  nástroje jde rozbalit (vstup a výstup). U odpovědi je počet volání LLM, tokeny a odhad ceny.
  Model jde přepnout (Sonnet 5.5 / Haiku 5.5). Panel **🕘 Historie** slouží k otevření
  a smazání uložených konverzací.
- **🔮 Koule:** věštecká koule s animací. Stejnou otázku v jedné session nejde položit dvakrát.
- **👕 Co na sebe:** doporučení oblečení podle předpovědi pro zvolený den a čas, nebo
  režim „Vyzkoušej si“ s posuvníkem teploty.
- **🎸 Queen:** výběr nálady → píseň od Queen.

Záložky Koule, Co na sebe a Queen volají nástroje **přímo, bez LLM**. Jsou proto zdarma
a hned. V chatu stejné nástroje používá Claude sám.

## Struktura projektu

```
src/tool_agent/
├── agent.py        # smyčka agenta, systémový prompt, paralelní volání, ošetření chyb
├── config.py       # načtení .env a validace nastavení
├── cli.py          # příkazová řádka (chat / ask / web / scenarios), logování
├── web.py          # FastAPI server, SSE stream, API pro záložky a historii
├── history.py      # ukládání / načítání / mazání konverzací
├── scenarios.py    # 9 testovacích scénářů s automatickou kontrolou
├── static/index.html   # celé webové rozhraní (HTML + CSS + JS v jednom souboru)
├── data/           # tycoon katalog, jmeniny, písně Queen (JSON)
└── tools/          # jeden soubor = jeden nebo více nástrojů + registr ALL_TOOLS
tests/              # pytest – falešný model, falešná API, žádné náklady
scripts/download_name_days.py   # jednorázové stažení dat jmenin
```

## Testy

```bash
uv run pytest       # 221 testů za ~7 s
```

Testy nevolají skutečné API ani internet. Model nahrazuje skriptovaný falešný klient,
externí služby se podvrhují přes `monkeypatch` a náhoda má pevný seed. Testují se nástroje
(výpočty, validace, chybové stavy), smyčka agenta (chyby nástrojů, limit kroků, rollback
historie), paralelní běh, CLI, historie i webové API.
