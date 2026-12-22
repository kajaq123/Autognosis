# Issues and TODOs — jedno miejsce do sprawdzania

> Rój dopisuje tutaj issue, TODO i pytania otwarte.
> Format: `## [ID] Tytuł` + opis + `Status: open|in-progress|done`.

## [I-001] Implementacja rdzenia role-free w `src/`
Zaimplementowano `src/agent.py`, `src/swarm.py`, `src/main.py`, `src/board.py`,
`src/tools.py`, `src/llm.py`, `src/memory.py`. Agent domyślnie ma `role=None`;
rola pojawia się tylko z `--role-prompt` użytkownika.
Status: done

## [I-002] Prywatna pamięć per agent
`PrivateMemory` zapisuje do `<base_dir>/<agent_id>.jsonl`. Żadna metoda nie
przyjmuje `agent_id` ani `path` — nie ma API do czytania cudzej pamięci.
Plik jest tworzony w konstruktorze, trwałość między runami zachowana.
Status: done

## [I-003] Koordynacja bez lidera
Wiadomości + append-only tablica (`Board`, `seq` monotoniczny). Brak lidera
i stałej kolejności. W pierwszym runie odnotowano 23 wiadomości i 21 broadcastów.
Status: done

## [I-004] Role tylko od użytkownika
`role_prompt` z zewnątrz jako jedyny wyjątek (`Agent.role_prompt`). Testy
`test_no_hardcoded_role_or_persona_in_source` i `test_agent_role_is_none_by_default`
przechodzą. Role nie są zapisywane jako stała tożsamość agenta.
Status: done

## [I-005] Endpointy i klucz z configu
`config.example.json` + `src/llm.py`: `base_url`/`model` z pliku, klucz z
zmiennej środowiskowej w runtime, nigdy z dysku i nigdy w logach.
Status: done

## [I-006] Testy
`python3 -m pytest -q` → **63 passed**. Pokrycie: brak ról, izolacja pamięci,
`finish()`, sandbox ścieżek, wiadomości, tablica, config, klucz.
Status: done

## [I-007] Porównanie z single-agentem
Nadal nie zmierzono, czy 4-agentowy przebieg bije jednego agenta na tym samym
zadaniu. Potrzebny baseline (analog ADR-003 w starym projekcie).
Status: open

## [I-008] Podłączenie konta GitHub
Repo jest lokalne na z440 (`/home/kamil/llm-swarm-harness`). Użytkownik podłączy
konto później — dodać remote bez zmiany historii commitów.
Status: open

## [I-009] Monitor webowy harnessu
Harness docelowy ma własny CLI (`python3 -m src.main`). Oddzielny monitor
webowy roju działa na `http://192.168.188.45:8777` (orchestrator w `~/free-swarm`).
Status: done

---

## Log runów (fakty z `events.jsonl`)

| Run | Czas | Wynik | Co się stało |
|---|---|---|---|
| 1 | 1642 s | `success=false` (timeout 1500 s) | 4 agenty na GPU0+GPU1, 150 tool calli, 20 zapisów plików, 16 uruchomień Python, 23 wiadomości. Powstały moduły `src/*.py` i testy. Nie zdążono skomitować. |
| 2 | 510 s | `success=true` | 4 agenty, 96 tool calli. Naprawiono 4 błędy, 63/63 testów przechodzi, commit `83f3e7e`. |

**Weryfikacja niezależna (po runie 2):** `python3 -m pytest -q` → 63 passed;
`python3 -m src.main "verify the harness works offline" --dry-run` → `RESULT: fake answer from agent_0`, rc=0;
`git status --short` → pusto.
